"""
uia_tree_to_markdown.py
=======================

Convert a ``UiaTree`` JSON snapshot (as produced by
``windows_automation.dump_tree_json``) into Markdown or plain text,
retaining as much of the rendered structure as the UI Automation tree
exposes — including the position/viewport information that the
``[0, 0, 0, 0]`` rectangles otherwise hide.

The converter is generic: it knows the UIA property shape, not any
particular web app. DeepSeek / ChatGPT / a desktop app all dump the
same way and all render the same way. Site-specific polish (things
like "wrap the 'Thought for N seconds' marker in a <details> block")
belongs in a thin post-processing layer on top of this module, not in
the core renderer.

Three rendering modes
---------------------
``rendered`` (default)
    Clean, readable Markdown that mirrors what a sighted user sees.
    ``Text`` nodes become paragraphs, ``Separator`` becomes a horizontal
    rule, ``Hyperlink`` becomes ``[text]``, a named ``Button`` becomes an
    inline marker, an ``Edit`` control becomes an italic placeholder,
    and decorative icon-only ``Image``/``Button`` nodes are dropped
    (toggle with ``--no-prune``).

``tree``
    Full indented bullet outline of *every* node, ``control_type`` plus
    name, in the chosen reading order — essentially ``UiaTree.dump()``
    but as Markdown. Use this when you need to see the raw structure,
    including the empty/icon nodes that ``rendered`` mode hides.

``debug``
    ``tree`` mode plus ``automation_id``, ``class_name``, ``rectangle``
    and ``position`` annotations on every node.

Position classification
-----------------------
Every node is classified against the viewport (the root ``Document``
rectangle — for a browser dump that is the Chrome render-widget-host
bounds in screen coordinates):

    ``virtualized``  rect missing or ``[0,0,0,0]`` — Chrome did not lay
                     it out (scrolled far off the viewport). Still holds
                     real text.
    ``onscreen``     real rect, fully inside the viewport.
    ``partial``      real rect, straddles a viewport edge.
    ``offscreen``    real rect, no intersection with the viewport.
    ``real``         real rect but no viewport is known, so the
                     on/partial/off breakdown is unavailable.

This is the bit that was missing before: you can now *see* which nodes
are virtualized, and you can filter to just the reliable part
(``--viewport visible`` keeps ``onscreen`` + ``partial``).

Reading order
-------------
Two orders are supported, set with ``--order``:

``dom`` (default)
    Children emitted in array order. Correct for Chromium's a11y tree
    (DOM order == visual order there) and the only order that works
    when most children are virtualized.

``rect``
    Within each parent, children with real rectangles are sorted by
    ``(top, left)`` so output follows visual order even when DOM order
    diverges (CSS ``flex-direction: row-reverse``, absolute positioning,
    grid placement). Virtualized siblings keep their DOM-order position
    relative to the real block via a proxy key (nearest preceding real
    sibling's ``(top, left)`` + epsilon, or the first following real
    sibling's ``(top, left)`` − epsilon if none precedes). If every
    sibling is virtualized, DOM order is kept unchanged — rect sort is
    meaningless without at least one real anchor.

Viewport filtering
------------------
``--viewport`` restricts emission to one position class (filtering is
applied at emission time; the walk always descends, so a non-matching
container can still yield matching children):

    all          no filter (default)
    virtualized  only zero-rect nodes
    real         everything with a real rect (onscreen + partial + offscreen)
    onscreen     fully inside the viewport (includes ``real`` as a
                 fallback when no viewport is known, so the filter does
                 not silently empty the output)
    partial      straddling a viewport edge
    offscreen    real rect, no viewport intersection
    visible      onscreen + partial  ← "just what the user can see now"

CLI
---
::

    python uia_tree_to_markdown.py input.json -o output.md
    python uia_tree_to_markdown.py input.json --mode tree
    python uia_tree_to_markdown.py input.json --mode debug --rect
    python uia_tree_to_markdown.py input.json --viewport visible
    python uia_tree_to_markdown.py input.json --order rect
    python uia_tree_to_markdown.py input.json --show-position
    python uia_tree_to_markdown.py input.json --stats

Library
-------
::

    from uia_tree_to_markdown import UiaSnapshot, render_markdown

    snap = UiaSnapshot.from_json_file("input.json")
    snap.position_counts()         # {'virtualized': 228, 'onscreen': 117, ...}
    md = render_markdown(snap, mode="rendered",
                         viewport_filter="visible", order="rect")

This module is pure stdlib and has no pywinauto dependency, so it runs
on any platform — including a Linux sandbox where the live UIA API is
not available.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple


# --------------------------------------------------------------------------- #
# data layer — reconstruct a pure-data tree from the dump_tree_json payload
# --------------------------------------------------------------------------- #


@dataclass
class UiaNode:
    """One snapshot node. Mirrors the fields written by ``dump_tree_json``.

    The live pywinauto wrapper is intentionally NOT carried here: this
    object is offline data only, so it can be pickled, walked, edited
    and re-rendered without touching the UI Automation API.
    """

    control_type: str = ""
    name: str = ""
    automation_id: str = ""
    class_name: str = ""
    enabled: bool = True
    visible: bool = True
    depth: int = 0
    rectangle: Optional[List[int]] = None
    value: str = ""
    # Font attributes captured by dump_tree_json(capture_text_attributes=True)
    # via UIA TextPattern. Absent/None == not emphasized (or unknown); the
    # converter wraps a node's text in *italic* / **bold** only when the
    # corresponding flag is True. See windows_automation.py.
    bold: Optional[bool] = None
    italic: Optional[bool] = None
    children: List["UiaNode"] = field(default_factory=list)
    parent: Optional["UiaNode"] = None
    truncated: bool = False

    @classmethod
    def from_dict(cls, d: Dict[str, Any],
                  parent: Optional["UiaNode"] = None) -> "UiaNode":
        """Build a node (and recursively its subtree) from a JSON dict.

        Handles the ``{"_truncated": True}`` sentinel that
        ``dump_tree_json`` emits once ``max_nodes`` is exhausted, so the
        tree stays valid even when the dump was cut short.
        """
        if d.get("_truncated"):
            node = cls(control_type="_truncated", truncated=True,
                       name="[subtree truncated by dump_tree_json max_nodes]",
                       parent=parent)
            return node
        node = cls(
            control_type=str(d.get("control_type", "")),
            name=str(d.get("name", "")),
            automation_id=str(d.get("automation_id", "")),
            class_name=str(d.get("class_name", "")),
            enabled=bool(d.get("enabled", True)),
            visible=bool(d.get("visible", True)),
            depth=int(d.get("depth", 0)),
            rectangle=list(d["rectangle"]) if d.get("rectangle") else None,
            value=str(d.get("value", "") or ""),
            bold=d.get("bold"),
            italic=d.get("italic"),
            parent=parent,
        )
        for cd in d.get("children", []) or []:
            node.children.append(cls.from_dict(cd, node))
        return node

    @property
    def is_leaf(self) -> bool:
        return not self.children

    @property
    def text(self) -> str:
        """The visible string this node contributes to the render.

        ``value`` (the ValuePattern text of Edit/Document controls) is
        the real editable content when present and wins over ``name``;
        otherwise the UIA ``Name`` property is what gets shown.
        """
        return self.value or self.name or ""

    def walk(self) -> Iterator["UiaNode"]:
        """Depth-first, pre-order — same order as ``UiaTree.walk``."""
        yield self
        for c in self.children:
            yield from c.walk()


@dataclass
class UiaSnapshot:
    """A materialized tree rooted at a single node, loaded from JSON."""

    root: UiaNode

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "UiaSnapshot":
        return cls(root=UiaNode.from_dict(d))

    @classmethod
    def from_json_file(cls, path: str | Path) -> "UiaSnapshot":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_json_str(cls, s: str) -> "UiaSnapshot":
        return cls.from_dict(json.loads(s))

    def walk(self) -> Iterator[UiaNode]:
        yield from self.root.walk()

    def __len__(self) -> int:
        return sum(1 for _ in self.walk())

    @property
    def viewport(self) -> Optional[Tuple[int, int, int, int]]:
        """The on-screen viewport, taken from the root node's rectangle.

        For a browser dump the root ``Document`` rectangle is the Chrome
        render-widget-host bounds in screen coordinates — i.e. the
        viewport every other rect is reported against. Returns ``None``
        if the root has no real rectangle (so on/partial/off
        classification is unavailable and real-rect nodes classify as
        ``"real"``).
        """
        r = self.root.rectangle
        if not _has_real_rect(self.root):
            return None
        return (r[0], r[1], r[2], r[3])

    def classify(self, node: UiaNode) -> str:
        """Position class of *node* relative to this snapshot's viewport."""
        return classify_position(node, self.viewport)

    def position_counts(self) -> Dict[str, int]:
        """Node counts by position class — the ``--stats`` breakdown."""
        c: Counter = Counter(self.classify(n) for n in self.walk())
        return dict(c)


# --------------------------------------------------------------------------- #
# geometry helpers — rectangles, viewport classification, reading order
# --------------------------------------------------------------------------- #

# Position class constants (also the strings used in --viewport).
POSITION_VIRTUALIZED = "virtualized"
POSITION_ONSCREEN = "onscreen"
POSITION_PARTIAL = "partial"
POSITION_OFFSCREEN = "offscreen"
POSITION_REAL = "real"  # has a rect but no viewport to classify against

# Map --viewport filter value to the set of position classes it keeps.
# ``None`` means "no filtering". The ``"real"`` class is included in
# onscreen/visible as a fallback so those filters do not silently empty
# the output when the dump has no viewport (root rect missing/zero).
_FILTER_SETS: Dict[str, Optional[set]] = {
    "all": None,
    "virtualized": {POSITION_VIRTUALIZED},
    "real": {POSITION_ONSCREEN, POSITION_PARTIAL, POSITION_OFFSCREEN, POSITION_REAL},
    "onscreen": {POSITION_ONSCREEN, POSITION_REAL},
    "partial": {POSITION_PARTIAL},
    "offscreen": {POSITION_OFFSCREEN},
    "visible": {POSITION_ONSCREEN, POSITION_PARTIAL, POSITION_REAL},
}


def _has_real_rect(node: UiaNode) -> bool:
    """True if *node* has a non-zero rectangle.

    Chrome reports ``[0, 0, 0, 0]`` for content it has virtualized
    (scrolled far off the viewport and not laid out). We treat that the
    same as a missing rect — the node still holds real text, but its
    position is unknown.
    """
    r = node.rectangle
    return bool(r) and not (r[0] == 0 and r[1] == 0 and r[2] == 0 and r[3] == 0)


def classify_position(node: UiaNode,
                      viewport: Optional[Tuple[int, int, int, int]] = None) -> str:
    """Classify *node* by where its rectangle sits relative to *viewport*.

    See the module docstring for the five return values. The viewport
    is ``(left, top, right, bottom)`` in the same coordinate space as
    the node rectangles (screen coordinates for a browser dump).
    """
    if not _has_real_rect(node):
        return POSITION_VIRTUALIZED
    if viewport is None:
        return POSITION_REAL
    vl, vt, vr, vb = viewport
    l, t, rr, b = node.rectangle[0], node.rectangle[1], node.rectangle[2], node.rectangle[3]
    # Standard axis-aligned intersection test.
    intersects = not (rr <= vl or l >= vr or b <= vt or t >= vb)
    if not intersects:
        return POSITION_OFFSCREEN
    fully_inside = (l >= vl and t >= vt and rr <= vr and b <= vb)
    return POSITION_ONSCREEN if fully_inside else POSITION_PARTIAL


def _order_children(children: List[UiaNode], order: str) -> List[UiaNode]:
    """Return *children* in the requested reading order.

    ``dom`` returns them unchanged. ``rect`` sorts by ``(top, left)``
    using a proxy key for virtualized siblings so they keep DOM-order
    position relative to the real-rect block; if no sibling has a real
    rect, DOM order is returned (rect sort is meaningless without an
    anchor).
    """
    if order == "dom" or len(children) <= 1:
        return list(children)
    if not any(_has_real_rect(c) for c in children):
        return list(children)
    # First following real sibling's (top, left) — anchor for virtualized
    # nodes that precede every real sibling.
    first_following = next(
        ((c.rectangle[1], c.rectangle[0]) for c in children if _has_real_rect(c)),
        None,
    )
    # Nearest preceding real sibling's (top, left) per index, in one pass.
    preceding: List[Optional[Tuple[int, int]]] = []
    last: Optional[Tuple[int, int]] = None
    for c in children:
        if _has_real_rect(c):
            last = (c.rectangle[1], c.rectangle[0])
        preceding.append(last)

    def key(idx_node: Tuple[int, UiaNode]) -> Tuple[float, float, int]:
        i, n = idx_node
        if _has_real_rect(n):
            # Real node: sort by (top, left). Tie-break by DOM index so
            # overlapping rects keep document order.
            return (float(n.rectangle[1]), float(n.rectangle[0]), i)
        prev = preceding[i]
        if prev is not None:
            # Virtualized node with a real sibling before it in DOM
            # order: place it just after that sibling's (top, left).
            return (float(prev[0]), float(prev[1]) + 0.5, i)
        # Virtualized node before any real sibling: place it just before
        # the first following real sibling's (top, left).
        assert first_following is not None  # guaranteed by the early guard
        return (float(first_following[0]) - 0.5, float(first_following[1]), i)

    return [n for _, n in sorted(enumerate(children), key=key)]


# --------------------------------------------------------------------------- #
# rendering layer
# --------------------------------------------------------------------------- #

# Control types whose own Name reads as a section heading (page title,
# region label, dialog title …). Rendered as # / ## / ### by depth.
_HEADING_TYPES = {"Document", "Window", "Pane", "Group", "Section"}

# Container types that introduce list structure. We descend into them
# without emitting anything ourselves; ListItems get the bullets.
_LIST_TYPES = {"List", "Tree"}
_LISTITEM_TYPES = {"ListItem", "TreeItem"}

# Types we render as plain paragraph text.
_TEXT_TYPES = {"Text", "Edit", "Static"}

# Subset that contributes *inline* text runs (paragraph content), used by
# the inline-run coalescer. ``Edit`` is excluded — an input box is a block,
# not a run — and is handled by its own branch before coalescing runs.
_INLINE_TEXT_TYPES = {"Text", "Static"}

# Unnamed containers that act as transparent inline-flow wrappers (a
# ``<p>`` or ``<span>`` with no heading-worthy name). When every child is
# inline-flow, the wrapper is flattened into the surrounding paragraph
# instead of emitting each child as its own block.
_INLINE_WRAPPER_TYPES = {"Group", "Pane", "Section"}

# Terminal punctuation that ends a sentence/paragraph — the coalescer uses
# this to decide where one paragraph ends and the next begins. Includes
# CJK full-width forms so the same rule works on Chinese/Japanese prose.
_TERMINAL_PUNCT = ".!?:…)]\"'。！？：）」』"

# Types that are usually decorative chrome (icons, scrollbars, thumbs).
# In ``rendered`` mode with ``prune_decorative=True`` (the default),
# the ones with no Name are dropped entirely.
_DECORATIVE_TYPES = {"Image", "Button", "ToolBar", "ScrollBar", "Thumb",
                     "Spinner", "Grip", "TitleBar", "StatusBar"}


def _ct_is(ct: str, names: set) -> bool:
    """Case-insensitive control_type membership test.

    UIA / pywinauto reports types in title case ("Text", "Hyperlink")
    but we tolerate drift either way.
    """
    return bool(ct) and ct.lower() in {n.lower() for n in names}


def _is_blank(s: str) -> bool:
    return not s or not s.strip()


_WS_RUN_RE = re.compile(r"[ \t\r\f\v]+")


def _norm_ws(s: str) -> str:
    """Collapse runs of spaces/tabs to a single space, preserve newlines.

    Browsers and the UIA layer often hand us text padded with multiple
    spaces (see the DeepSeek user-message node that crams OOC + IC into
    one string with 3+ spaces between them). Markdown collapses these
    anyway, but cleaning them up front makes the raw .md readable too.
    Newlines are kept because a Text node can legitimately hold
    multi-line content (a code block, a stanza).
    """
    out_lines = []
    for line in s.split("\n"):
        out_lines.append(_WS_RUN_RE.sub(" ", line).strip())
    return "\n".join(out_lines).strip()


def _clip(s: str, limit: Optional[int]) -> str:
    s = s.strip()
    if limit and len(s) > limit:
        s = s[:limit] + "…"
    return s


def _mark(node: "UiaNode", text: str) -> str:
    """Wrap *text* in Markdown emphasis markers based on the node's captured
    UIA TextPattern font attributes.

    ``bold``+``italic`` -> ``***text***`` (bold-italic), ``bold`` only ->
    ``**text**``, ``italic`` only -> ``*text*``. A node with no captured
    attributes (the default dump) is left untouched, so absence of
    ``capture_text_attributes`` at capture time means the output is
    byte-identical to before.

    Note: this wraps the *emitted* text only. Coalescing decisions
    (lowercase-continuation, terminal-punctuation) are made on the raw
    fragment text before marking, so an italic ``stopped`` is still
    recognized as a mid-sentence run and joined to ``Here, they``.
    """
    b = getattr(node, "bold", None) is True
    i = getattr(node, "italic", None) is True
    if b and i:
        return f"***{text}***"
    if b:
        return f"**{text}**"
    if i:
        return f"*{text}*"
    return text


class MarkdownRenderer:
    """The renderer. Stateless except for its configuration."""

    def __init__(
        self,
        *,
        mode: str = "rendered",
        prune_decorative: bool = True,
        include_metadata: bool = False,
        include_rect: bool = False,
        include_position: Optional[bool] = None,
        indent: str = "  ",
        max_text_len: Optional[int] = None,
        collapse_blank_lines: bool = True,
        order: str = "dom",
        viewport_filter: str = "all",
        show_position: bool = False,
        coalesce_inline_runs: bool = True,
    ) -> None:
        if mode not in ("rendered", "tree", "debug"):
            raise ValueError(f"unknown mode {mode!r}; "
                             f"expected rendered|tree|debug")
        if order not in ("dom", "rect"):
            raise ValueError(f"unknown order {order!r}; expected dom|rect")
        if viewport_filter not in _FILTER_SETS:
            raise ValueError(f"unknown viewport filter {viewport_filter!r}; "
                             f"expected one of {sorted(_FILTER_SETS)}")
        self.mode = mode
        self.prune_decorative = prune_decorative
        # rect implies metadata — a bare rect with no aid/cls context is useless.
        self.include_metadata = include_metadata or mode == "debug" or include_rect
        self.include_rect = include_rect or mode == "debug"
        # position is part of debug's metadata; opt-in elsewhere via show_position.
        if include_position is None:
            self.include_position = show_position or mode == "debug"
        else:
            self.include_position = include_position
        self.show_position = show_position or self.include_position
        self.indent = indent
        self.max_text_len = max_text_len
        self.collapse_blank = collapse_blank_lines
        self.order = order
        self.viewport_filter = viewport_filter
        self._filter_set = _FILTER_SETS[viewport_filter]
        # Inline-run coalescing (rendered mode only): joins consecutive
        # Text fragments that Chromium splits out of one paragraph (italic
        # / bold <em>/<strong> runs, trailing punctuation) back into a
        # single emitted paragraph. Toggle with --no-coalesce.
        self.coalesce_inline_runs = coalesce_inline_runs

    # ----- public entry point ------------------------------------------- #

    def render(self, snapshot: UiaSnapshot) -> str:
        viewport = snapshot.viewport
        blocks: List[str] = []
        if self.mode in ("tree", "debug"):
            self._render_tree(snapshot.root, viewport, blocks)
        else:
            self._render_rendered(snapshot.root, viewport, blocks)
        out = "\n\n".join(b for b in blocks if b is not None and b.strip() != "")
        if self.collapse_blank:
            out = re.sub(r"\n{3,}", "\n\n", out)
        return out.strip() + "\n"

    # ----- helpers shared by all modes --------------------------------- #

    def _ordered_children(self, node: UiaNode) -> List[UiaNode]:
        return _order_children(node.children, self.order)

    def _passes_filter(self, node: UiaNode,
                       viewport: Optional[Tuple[int, int, int, int]]) -> bool:
        if self._filter_set is None:
            return True
        return classify_position(node, viewport) in self._filter_set

    def _pos_tag(self, node: UiaNode,
                 viewport: Optional[Tuple[int, int, int, int]]) -> str:
        return classify_position(node, viewport)

    # ----- tree / debug mode -------------------------------------------- #

    def _render_tree(self, node: UiaNode,
                     viewport: Optional[Tuple[int, int, int, int]],
                     out: List[str]) -> None:
        prefix = self.indent * node.depth
        bullet = "- " if node.depth > 0 else ""
        ct = node.control_type or "?"
        label = node.name.replace("\n", " ")
        if len(label) > 80:
            label = label[:77] + "…"
        meta = self._meta_str(node, viewport)
        if label:
            out.append(f"{prefix}{bullet}<{ct}> {label!r}{meta}")
        else:
            out.append(f"{prefix}{bullet}<{ct}>{meta}")
        for c in self._ordered_children(node):
            self._render_tree(c, viewport, out)

    def _meta_str(self, node: UiaNode,
                  viewport: Optional[Tuple[int, int, int, int]]) -> str:
        if not self.include_metadata and not self.include_position:
            return ""
        parts: List[str] = []
        if self.include_position:
            parts.append(f"pos={self._pos_tag(node, viewport)}")
        if self.include_metadata:
            if node.automation_id:
                parts.append(f"aid={node.automation_id!r}")
            if node.class_name:
                parts.append(f"cls={node.class_name!r}")
            if self.include_rect and node.rectangle:
                parts.append(f"rect=tuple({', '.join(map(str, node.rectangle))})")
            if not node.visible:
                parts.append("hidden")
            if not node.enabled:
                parts.append("disabled")
        return f"  [{', '.join(parts)}]" if parts else ""

    # ----- rendered mode ------------------------------------------------ #

    def _render_rendered(self, node: UiaNode,
                         viewport: Optional[Tuple[int, int, int, int]],
                         out: List[str]) -> None:
        ct = (node.control_type or "").strip()
        text = node.text

        # dump_tree_json sentinel — surface it so the reader knows the
        # tree was cut short rather than silently ending.
        if node.truncated:
            self._emit(out, node, viewport, "_[subtree truncated by max_nodes]_")
            return

        # Viewport filter: a node that fails the filter is not emitted,
        # but we still descend — a non-matching container may hold
        # matching children (e.g. a virtualized Group wrapping an
        # onscreen Text). This is what makes --viewport visible able to
        # pull just the on-screen content out of a mostly-virtualized
        # tree.
        passes = self._passes_filter(node, viewport)

        # Section / page / region heading. We emit the Name as a
        # heading and descend for the body, but we do NOT also re-emit
        # the Name as a paragraph — that would duplicate it.
        if _ct_is(ct, _HEADING_TYPES) and not _is_blank(text):
            if passes:
                level = min(6, max(1, node.depth + 1))
                self._emit(out, node, viewport,
                           f"{'#' * level} {_clip(text, self.max_text_len)}")
            self._render_children(node, viewport, out)
            return

        # Horizontal rule. (DeepSeek inserts one between OOC and IC.)
        if _ct_is(ct, {"Separator"}):
            if passes:
                self._emit(out, node, viewport, "---")
            self._render_children(node, viewport, out)
            return

        # Hyperlink: emit [text]. We deliberately skip the children:
        # in the UIA tree a hyperlink wraps a Text node that repeats the
        # link's own Name, so descending would duplicate it. If a real
        # nested structure appears (rare), the tree/debug mode shows it.
        if _ct_is(ct, {"Hyperlink"}):
            if passes:
                if not _is_blank(text):
                    self._emit(out, node, viewport,
                               f"[{_clip(_norm_ws(text), self.max_text_len)}]")
                elif not self.prune_decorative:
                    self._emit(out, node, viewport, "_[hyperlink (no label)]_")
            return

        # Edit / input box: render as an italic placeholder so it is
        # visible in the output but clearly not content text.
        if _ct_is(ct, {"Edit"}):
            if passes:
                placeholder = _norm_ws(text) if not _is_blank(text) else "(empty input)"
                self._emit(out, node, viewport,
                           f"_[edit: {_clip(placeholder, self.max_text_len)}]_")
            return

        # Buttons. Named ones become an inline marker; icon-only ones
        # are dropped by default (they are toolbars of svg icons that
        # carry no readable text) but can be kept with --no-prune.
        if _ct_is(ct, {"Button"}):
            if passes:
                if not _is_blank(text):
                    self._emit(out, node, viewport,
                               f"_[button: {_clip(_norm_ws(text), self.max_text_len)}]_")
                elif not self.prune_decorative:
                    self._emit(out, node, viewport, "_[button (icon-only)]_")
            # children are usually an icon Image; skip in rendered mode
            return

        # Images: keep only if they expose alt text (a Name). Pure
        # decorative images are dropped unless --no-prune.
        if _ct_is(ct, {"Image"}):
            if passes:
                if not _is_blank(text):
                    self._emit(out, node, viewport,
                               f"_[image: {_clip(_norm_ws(text), self.max_text_len)}]_")
                elif not self.prune_decorative:
                    self._emit(out, node, viewport, "_[image]_")
            return

        # List / ListItem structure.
        if _ct_is(ct, _LIST_TYPES):
            self._render_children(node, viewport, out)
            return
        if _ct_is(ct, _LISTITEM_TYPES):
            sub: List[str] = []
            self._render_children(node, viewport, sub)
            joined = " ".join(s.strip() for s in sub if s and s.strip())
            if passes and joined:
                self._emit(out, node, viewport,
                           f"- {_clip(joined, self.max_text_len)}")
            return

        # Plain text paragraph. This is the common case: chat content,
        # labels, captions. Multi-line text keeps its newlines (Markdown
        # renders them as soft breaks inside the paragraph).
        if _ct_is(ct, _TEXT_TYPES) or ct == "":
            if passes and not _is_blank(text):
                self._emit(out, node, viewport,
                           _mark(node, _clip(_norm_ws(text), self.max_text_len)))
            self._render_children(node, viewport, out)
            return

        # Fallback for any other control type: if it has a Name, emit
        # it as a paragraph; always descend so we never lose subtree
        # content just because we did not recognize the wrapper type.
        if passes and not _is_blank(text):
            self._emit(out, node, viewport, _clip(_norm_ws(text), self.max_text_len))
        self._render_children(node, viewport, out)

    def _render_children(self, node: UiaNode,
                         viewport: Optional[Tuple[int, int, int, int]],
                         out: List[str]) -> None:
        children = self._ordered_children(node)
        if not self.coalesce_inline_runs:
            for c in children:
                self._render_rendered(c, viewport, out)
            return
        # Group maximal runs of consecutive inline-flow siblings and emit
        # each run as one or more coalesced paragraphs; non-inline siblings
        # (headings, separators, hyperlinks, buttons, lists, …) break the
        # run and render through the normal per-node path.
        i = 0
        n = len(children)
        while i < n:
            if self._is_inline_flow(children[i]):
                run_start = i
                while i < n and self._is_inline_flow(children[i]):
                    i += 1
                run = children[run_start:i]
                frags: List[Tuple[UiaNode, str]] = []
                for r in run:
                    self._gather_inline_fragments(r, viewport, frags)
                for para_node, para_text in self._coalesce_paragraphs(frags):
                    self._emit(out, para_node, viewport,
                               _clip(para_text, self.max_text_len))
            else:
                self._render_rendered(children[i], viewport, out)
                i += 1

    # ----- inline-run coalescing (rendered mode only) ------------------- #
    #
    # Chromium splits a paragraph containing inline emphasis (<em>/<strong>)
    # into sibling Text nodes: "Here, they" / "stopped" / ".". Without
    # coalescing each becomes its own paragraph, scattering the sentence
    # across extra blank lines. The coalescer gathers consecutive
    # inline-flow fragments in document order and splits them back into
    # paragraphs by a terminal-punctuation heuristic — no rect / Y-height
    # tracking involved (DeepSeek's rects are not reliable enough for that,
    # and the split survives virtualization where rects are zero anyway).

    def _is_inline_flow(self, node: UiaNode) -> bool:
        """True if *node* should be folded into a paragraph rather than
        emitted as its own block: a Text/Static node (leaf, or with only
        inline-flow children), or an unnamed Group/Pane/Section whose
        children are all inline-flow (a transparent <p>/<span> wrapper)."""
        ct = (node.control_type or "").strip()
        if _ct_is(ct, _INLINE_TEXT_TYPES) or ct == "":
            kids = self._ordered_children(node)
            if not kids:
                return True
            return all(self._is_inline_flow(k) for k in kids)
        if _ct_is(ct, _INLINE_WRAPPER_TYPES) and _is_blank(node.text):
            kids = self._ordered_children(node)
            if kids and all(self._is_inline_flow(k) for k in kids):
                return True
        return False

    def _gather_inline_fragments(
        self, node: UiaNode,
        viewport: Optional[Tuple[int, int, int, int]],
        out: List[Tuple[UiaNode, str]],
    ) -> None:
        """Append *node*'s inline text fragments to *out* as (node, text)
        pairs in document order. A node's own text is appended only when it
        passes the viewport filter; we always descend through inline-flow
        children so a filtered container can still yield passing
        descendants. Block children stop the descent (handled elsewhere)."""
        if self._passes_filter(node, viewport):
            t = node.text
            if not _is_blank(t):
                out.append((node, _norm_ws(t)))
        for c in self._ordered_children(node):
            if self._is_inline_flow(c):
                self._gather_inline_fragments(c, viewport, out)

    def _coalesce_paragraphs(
        self, frags: List[Tuple[UiaNode, str]],
    ) -> List[Tuple[UiaNode, str]]:
        """Split a flat list of (node, text) fragments into paragraphs.

        A fragment *continues* the current paragraph (is appended, not
        flushed) only when it is clearly a mid-sentence run:

          * it is pure trailing punctuation (``.``, ``,``) — attaches to
            the previous word with no space, so ``Here, they stopped`` +
            ``.`` becomes ``Here, they stopped.``, **or**
          * the buffer is non-empty AND does not end with terminal
            punctuation AND the fragment starts with a lowercase letter
            (``stopped`` after ``Here, they``).

        Everything else starts a new paragraph: a Capitalized or
        digit-leading fragment (``New chat``, ``Ctrl + J``, ``DeepThink``,
        ``2``) is treated as a separate label/element, not an inline run.
        This keeps sidebar items, toolbar buttons and overlay counters as
        their own blocks while still joining split emphasis like
        ``stopped``/``people``/``punished``.

        Limitation: a *capitalized* emphasized word (``*Paris*``) will
        still start its own paragraph — without font-attribute data
        (UIA TextPattern, which ``dump_tree_json`` does not capture) or
        reliable rect line-grouping, case is the only available signal.
        A multi-line fragment is flushed as its own block. Each output
        paragraph is attributed to the first fragment that started it,
        so ``--show-position`` tags the right node.
        """
        paras: List[Tuple[UiaNode, str]] = []
        buf: str = ""
        buf_node: Optional[UiaNode] = None

        def flush() -> None:
            nonlocal buf, buf_node
            if buf.strip():
                paras.append((buf_node, buf.strip()))
            buf = ""
            buf_node = None

        for node, frag in frags:
            if not frag or not frag.strip():
                continue
            if "\n" in frag:
                # A multi-line fragment is itself one block (newlines kept
                # as soft breaks, matching the pre-coalesce behavior).
                flush()
                paras.append((node, _mark(node, frag)))
                continue
            is_pure_punct = not re.search(r"[A-Za-z0-9]", frag)
            starts_lower = bool(frag) and frag[0].islower()
            ends_term = bool(buf) and buf[-1] in _TERMINAL_PUNCT
            is_continuation = bool(buf) and (
                is_pure_punct or (not ends_term and starts_lower)
            )
            if not is_continuation:
                flush()
            # Decisions above use the RAW fragment text (so an italic
            # "*stopped*" is still seen as a lowercase mid-sentence run);
            # the emitted buffer uses the MARKED text via _mark().
            marked = _mark(node, frag)
            if not buf:
                buf = marked
                buf_node = node
            elif is_pure_punct or frag[0] in _TERMINAL_PUNCT or frag[0] in ",;":
                # punctuation attaching to the previous word: no space
                buf = buf + marked
            else:
                buf = buf + " " + marked
        flush()
        return paras

    def _emit(self, out: List[str], node: UiaNode,
              viewport: Optional[Tuple[int, int, int, int]],
              block: str) -> None:
        """Append *block*, optionally preceded by an HTML comment carrying
        the node's position class.

        The comment is invisible in rendered Markdown but visible in the
        raw .md, which is what you want when debugging layout: you see
        the prose and the position side by side without the position
        polluting the readable text.
        """
        if self.show_position and self.mode == "rendered":
            pos = self._pos_tag(node, viewport)
            out.append(f"<!-- pos={pos} -->\n{block}")
        else:
            out.append(block)


# Convenience functional API.
def render_markdown(snapshot: UiaSnapshot, **kw: Any) -> str:
    return MarkdownRenderer(**kw).render(snapshot)


def render_text(snapshot: UiaSnapshot, **kw: Any) -> str:
    """Plain-text variant: Markdown with the markup stripped.

    Useful when the downstream consumer is a log line, a search index,
    or anything that does not want the ``#``, ``---`` and ``[...]``
    markers. Heading hashes become a short uppercase label line. HTML
    position comments (from ``show_position=True``) are dropped — use
    tree/debug mode if you need position in the output.
    """
    md = render_markdown(snapshot, **kw)
    lines: List[str] = []
    for line in md.splitlines():
        s = line.rstrip()
        # Drop show_position HTML comments in text mode.
        s = re.sub(r"<!--.*?-->", "", s).strip()
        if s.startswith("#"):
            # "# Title" -> "TITLE"
            lines.append(s.lstrip("#").strip().upper())
        elif s == "---":
            lines.append("─" * 40)
        elif s == "":
            continue
        else:
            # Strip the markup this renderer introduced, in an order
            # that avoids eating the inner text of semantic markers:
            #   1. full Markdown links  [text](url)   -> text
            #   2. our semantic markers _[edit: …]_   -> edit: …
            #   3. bare-bracket hyperlink labels [text] -> text
            # (2) must run before (3) or the inner brackets would be
            # stripped first and the ``_…_`` wrapper would no longer
            # match.
            s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
            s = re.sub(r"_\[([^\]]*)\]_", r"\1", s)
            s = re.sub(r"\[([^\]]*)\]", r"\1", s)
            lines.append(s)
    return "\n\n".join(lines).strip() + "\n"


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _cli(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(
        prog="uia_tree_to_markdown.py",
        description="Convert a UiaTree JSON snapshot to Markdown or text.",
    )
    p.add_argument("input", help="path to JSON file "
                                 "(windows_automation.dump_tree_json output)")
    p.add_argument("-o", "--output", help="output file (default: stdout)")
    p.add_argument("--format", choices=("markdown", "text"), default="markdown",
                   help="markdown (default) or stripped plain text")
    p.add_argument("--mode", choices=("rendered", "tree", "debug"),
                   default="rendered",
                   help="rendered = clean readable output (default); "
                        "tree = full bulleted outline; debug = tree + metadata")
    p.add_argument("--no-prune", dest="prune_decorative", action="store_false",
                   help="keep icon-only Image/Button nodes in rendered mode")
    p.add_argument("--no-coalesce", dest="coalesce", action="store_false",
                   help="disable inline-run coalescing: emit each Text node "
                        "as its own paragraph (v1 behavior; reproduces the "
                        "'stopped' / '.' extra-line artifact on prose with "
                        "inline emphasis)")
    p.add_argument("--metadata", action="store_true",
                   help="include automation_id / class_name (forced in debug)")
    p.add_argument("--rect", action="store_true",
                   help="include rectangles (forces --metadata)")
    p.add_argument("--show-position", action="store_true",
                   help="annotate each block with its position class "
                        "(onscreen/partial/offscreen/virtualized); "
                        "always on in debug mode")
    p.add_argument("--order", choices=("dom", "rect"), default="dom",
                   help="reading order: dom (default, array order) or "
                        "rect (sort siblings by top,left; virtualized "
                        "siblings keep DOM position via a proxy key)")
    p.add_argument("--viewport",
                   choices=sorted(_FILTER_SETS), default="all",
                   help="restrict emission to one position class: "
                        "all (default), virtualized, real, onscreen, "
                        "partial, offscreen, visible (= onscreen+partial). "
                        "The walk still descends into filtered-out nodes, "
                        "so visible content inside a virtualized container "
                        "is still emitted.")
    p.add_argument("--max-text", type=int, default=None,
                   help="truncate any text node to N chars (suffix …)")
    p.add_argument("--indent", default="  ",
                   help="indent unit for tree/debug mode (default: two spaces)")
    p.add_argument("--stats", action="store_true",
                   help="print position-class breakdown to stderr and exit; "
                        "do not render")
    args = p.parse_args(argv)

    snap = UiaSnapshot.from_json_file(args.input)

    if args.stats:
        counts = snap.position_counts()
        vp = snap.viewport
        total = len(snap)
        print(f"nodes: {total}", file=sys.stderr)
        print(f"viewport: {vp if vp is None else tuple(vp)}", file=sys.stderr)
        order = ["virtualized", "onscreen", "partial", "offscreen", "real"]
        for k in order:
            v = counts.get(k, 0)
            if v:
                print(f"  {k:11s} {v:5d}  ({v/total*100:4.1f}%)", file=sys.stderr)
        return 0

    renderer = MarkdownRenderer(
        mode=args.mode,
        prune_decorative=args.prune_decorative,
        include_metadata=args.metadata,
        include_rect=args.rect,
        show_position=args.show_position,
        indent=args.indent,
        max_text_len=args.max_text,
        order=args.order,
        viewport_filter=args.viewport,
        coalesce_inline_runs=args.coalesce,
    )

    if args.format == "text":
        # render_text reuses render_markdown, so we feed it the same
        # renderer config by passing through the kwargs it understands.
        out = render_text(snap,
                          mode=args.mode,
                          prune_decorative=args.prune_decorative,
                          include_metadata=args.metadata,
                          include_rect=args.rect,
                          show_position=args.show_position,
                          indent=args.indent,
                          max_text_len=args.max_text,
                          order=args.order,
                          viewport_filter=args.viewport,
                          coalesce_inline_runs=args.coalesce)
    else:
        out = renderer.render(snap)

    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
        note = (f", viewport={args.viewport}, order={args.order}"
                if args.viewport != "all" or args.order != "dom" else "")
        print(f"wrote {args.output} ({len(out)} bytes, "
              f"{len(snap)} nodes, mode={args.mode}, format={args.format}{note})",
              file=sys.stderr)
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
