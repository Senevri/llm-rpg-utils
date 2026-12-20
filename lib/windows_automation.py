"""
windows_automation.py

Structured traversal of UIA element trees.

Unlike the flat ``wrapper.descendants()`` walk in :mod:`lib.browser_util`,
this module builds a real tree of lightweight snapshot nodes using
``UIAWrapper.children()`` (direct children only), so per-site parsers can
reason about nesting: parent chains, control-type context, and offline
re-walks without touching the live UIAutomation API.

Typical use::

    from lib.windows_automation import UiaTree

    tree = UiaTree.build(doc_wrapper)
    for node in tree.iter_control("Text"):
        print(node.path(), node.text)

Font-attribute capture (opt-in)
-------------------------------
UIA exposes text formatting (bold / italic / font) NOT as tree properties
but through the **TextPattern** interface, queried per text range.
``dump_tree_json`` historically captured only ``control_type`` / ``name`` /
``automation_id`` / ``class_name`` / ``rectangle`` / ``value``, so bold and
italic were invisible at the source and unrecoverable downstream.

Pass ``capture_text_attributes=True`` to :meth:`UiaTree.build` /
:func:`dump_tree_json` to additionally query, for every ``Text`` / ``Document``
/ ``Edit`` node that supports TextPattern, the node's own
``TextPattern.DocumentRange`` attributes and attach ``bold`` / ``italic``
booleans to it. In Chromium-family browsers (Chrome, Edge, Thorium, Brave)
each split inline run is its own ``Text`` element and its own TextPattern
provider, so the per-leaf query resolves that leaf's style directly — no
document-wide attribute-run scan is needed.

This is Windows-only (pywinauto + comtypes) and is OFF by default; on any
failure (node does not support TextPattern, comtypes type-library not yet
generated, attribute reports the not-supported / mixed sentinel) a node is
left with no font data, identical to the original capture.
"""

from __future__ import annotations

import html as _html
import json
from pathlib import Path
from typing import Any, Callable, Iterator, List, Optional, Tuple


# --------------------------------------------------------------------------- #
# UIA pattern / text-attribute identifiers
# --------------------------------------------------------------------------- #
#
# UIA exposes text formatting through TextPattern text-attribute IDs, not
# through tree properties. There is NO dedicated "Bold" attribute in the
# UIA TextAttributeIds enum — bold is derived from FontWeightAttributeId
# (an int: 400 = normal, 700 = bold, 900 = heavy; >= 700 is bold).
#
# Values are the canonical UIAutomationClient PatternIds / TextAttributeIds
# enum members, hard-coded as ints so we do not depend on
# ``comtypes.gen.UIAutomationClient`` having been generated yet. We still
# try to import the named constants at first use for forward-compat.
_TEXT_PATTERN_ID = 10014        # UIA_TextPatternId
_ATTR_ITALIC = 40011            # UIA_ItalicAttributeId      -> bool
_ATTR_FONT_WEIGHT = 40007       # UIA_FontWeightAttributeId  -> int (>=700 bold)
_ATTR_FONT_NAME = 40005         # UIA_FontNameAttributeId     -> str
_ATTR_FONT_SIZE = 40006         # UIA_FontSizeAttributeId     -> float (pt)
_ATTR_UNDERLINE_STYLE = 40020   # UIA_UnderlineStyleAttributeId -> int/None
_ATTR_STRIKETHROUGH_STYLE = 40017  # UIA_StrikethroughStyleAttributeId

# Only bother probing these control types for TextPattern: anything else
# (Group, Pane, Button, Image, ...) never carries styled text runs.
_PROBE_CONTROL_TYPES = {"text", "document", "edit"}


def _get(obj, attr, default=None):
    try:
        value = getattr(obj, attr)
    except Exception:
        return default
    return value if value is not None else default


def _rect(wrapper):
    try:
        r = wrapper.rectangle()
        return (r.left, r.top, r.right, r.bottom)
    except Exception:
        return None

def _read_value(wrapper):
    """Read ValuePattern.Value from a pywinauto wrapper. Returns str or None.

    Tries the pywinauto convenience method first, then the raw COM pattern.
    Adjust the getter names to your pywinauto version if needed.
    """
    info = getattr(wrapper, "element_info", wrapper)
    for obj in (wrapper, info):
        getter = getattr(obj, "get_value", None)
        if callable(getter):
            try:
                v = getter()
                if v:
                    return v
            except Exception:
                pass
    # raw IUIAutomationValuePattern via the underlying element
    try:
        raw = getattr(info, "element", None) or getattr(info, "_element", None)
        if raw is not None:
            # pywinauto exposes pattern ids via uia_defines / comtypes
            from pywinauto.uia_defines import pattern_ids
            pat = raw.GetCurrentPattern(pattern_ids.ValuePattern)
            if pat:
                return pat.Value
    except Exception:
        return None
    return None


# --------------------------------------------------------------------------- #
# TextPattern font-attribute capture (Windows-only, opt-in)
# --------------------------------------------------------------------------- #

def _raw_element(info):
    """The underlying IUIAutomationElement behind a pywinauto element_info."""
    return getattr(info, "element", None) or getattr(info, "_element", None)


def _text_pattern_id() -> int:
    """Resolve the TextPattern id, preferring pywinauto's export then literal."""
    try:
        from pywinauto.uia_defines import pattern_ids as _pids
        v = getattr(_pids, "TextPattern", None)
        if v is None and isinstance(_pids, dict):
            v = _pids.get("TextPattern")
        if v is not None:
            return int(v)
    except Exception:
        pass
    return _TEXT_PATTERN_ID


def _get_text_pattern(raw):
    """Return an ``IUIAutomationTextPattern`` on *raw*, or ``None``.

    comtypes ``GetCurrentPattern(patternId)`` returns a ``POINTER(IUnknown)``;
    we QueryInterface to the concrete text-pattern interface. The
    ``comtypes.gen.UIAutomationClient`` module is generated lazily by
    pywinauto on first use, so the import is deferred to here.
    """
    if raw is None:
        return None
    try:
        unk = raw.GetCurrentPattern(_text_pattern_id())
    except Exception:
        return None
    if not unk:
        return None
    try:
        from comtypes.gen.UIAutomationClient import IUIAutomationTextPattern
        return unk.QueryInterface(IUIAutomationTextPattern)
    except Exception:
        # Older comtypes / type-lib path differences: try the alternate
        # generated-module name used by some comtypes versions.
        try:
            from comtypes.gen.UIAutomationClient import \
                IUIAutomationTextPattern as _TP  # noqa: F401
            return unk.QueryInterface(_TP)
        except Exception:
            return None


def _coerce_variant(v, kind):
    """Coerce a TextPattern VARIANT return value to a Python type.

    GetAttributeValue returns the attribute value as a VARIANT, which comtypes
    surfaces as a Python int / bool / float / str for real values, or as a
    POINTER(IUnknown) when the attribute is not supported for the range, or
    the mixed-value sentinel when the range spans several values. Both
    sentinels fail the coercion below and yield ``None`` (treated as
    "unknown"), so a leaf simply gets no font data — never a wrong value.
    """
    if v is None:
        return None
    try:
        if kind is bool:
            # VT_BOOL -> Python bool; int->bool fallback covers 0/1 returns.
            return bool(v)
        if kind is int:
            return int(v)
        if kind is float:
            return float(v)
        if kind is str:
            return str(v)
    except Exception:
        return None
    return None


def _capture_text_attributes(wrapper) -> Optional[dict]:
    """Query UIA TextPattern font attributes on *wrapper*.

    Returns a dict (``bold`` / ``italic`` / ``font_weight`` / ``font_name`` /
    ``font_size`` / ``underline`` / ``strikethrough`` / ``text``) or ``None``
    if the node does not support TextPattern. Any value may be ``None`` when
    the attribute is unsupported or mixed across the range.

    Windows-only; safe to call on Linux (returns ``None`` because the
    pywinauto / comtypes imports at first use raise).
    """
    try:
        info = getattr(wrapper, "element_info", wrapper)
        raw = _raw_element(info)
        pat = _get_text_pattern(raw)
        if pat is None:
            return None
        rng = getattr(pat, "DocumentRange", None)
        if rng is None:
            return None
        try:
            text = rng.GetText(-1) or ""
        except Exception:
            text = ""
        italic = _coerce_variant(_safe_get_attr(rng, _ATTR_ITALIC), bool)
        fw = _coerce_variant(_safe_get_attr(rng, _ATTR_FONT_WEIGHT), int)
        bold = None if fw is None else (fw >= 700)
        return {
            "text": text,
            "bold": bold,
            "italic": italic,
            "font_weight": fw,
            "font_name": _coerce_variant(_safe_get_attr(rng, _ATTR_FONT_NAME), str),
            "font_size": _coerce_variant(_safe_get_attr(rng, _ATTR_FONT_SIZE), float),
            "underline": _coerce_variant(_safe_get_attr(rng, _ATTR_UNDERLINE_STYLE), bool),
            "strikethrough": _coerce_variant(_safe_get_attr(rng, _ATTR_STRIKETHROUGH_STYLE), bool),
        }
    except Exception:
        return None


def _safe_get_attr(rng, attr_id):
    """GetAttributeValue guarded; returns the raw VARIANT or None."""
    try:
        return rng.GetAttributeValue(attr_id)
    except Exception:
        return None


class UiaNode:
    """Snapshot of one UIA element plus its position in the tree.

    UIA properties are read once, at build time, so the tree can be
    walked repeatedly without round-trips into the UIAutomation API.
    The pywinauto UIAWrapper is kept on ``.element`` for actions.

    ``bold`` / ``italic`` are populated only when the node was built with
    ``capture_text_attributes=True`` AND it exposed a UIA TextPattern with a
    definite (non-sentinel) value; otherwise they stay ``None``.
    """

    def __init__(self, element, control_type="", name="", automation_id="",
                 class_name="", rectangle=None, enabled=True, visible=True,
                 value: object | Any = "",
                 bold: Optional[bool] = None,
                 italic: Optional[bool] = None):
        self.element = element
        self.control_type = control_type
        self.name = name
        self.automation_id = automation_id
        self.class_name = class_name
        self.rectangle = rectangle
        self.enabled = enabled
        self.visible = visible
        self.children: List["UiaNode"] = []
        self.parent: Optional["UiaNode"] = None
        self.depth: int = 0
        self.value: object | Any = value
        self.bold: Optional[bool] = bold
        self.italic: Optional[bool] = italic

    @classmethod
    def from_wrapper(cls, wrapper, capture_text_attributes: bool = False):
        info = getattr(wrapper, "element_info", wrapper)
        control_type = _get(info, "control_type", "")
        value = ""
        if control_type.lower() in ("edit", "document"):
            value = _read_value(wrapper) or ""
        bold = italic = None
        if capture_text_attributes and control_type.lower() in _PROBE_CONTROL_TYPES:
            attrs = _capture_text_attributes(wrapper)
            if attrs is not None:
                bold = attrs["bold"]
                italic = attrs["italic"]
        return cls(
            element=wrapper,
            control_type=control_type,
            name=_get(info, "name", ""),
            automation_id=_get(info, "automation_id", ""),
            class_name=_get(info, "class_name", ""),
            rectangle=_rect(wrapper),
            enabled=_get(info, "enabled", True),
            visible=not _get(info, "offscreen", False),
            value=value,
            bold=bold,
            italic=italic,
        )

    @classmethod
    def from_dict(cls, d: dict, parent: Optional["UiaNode"] = None) -> "UiaNode":
        """Build an OFFLINE node (and recursively its subtree) from a
        ``dump_tree_json`` dict.

        ``.element`` is ``None`` — there is no live pywinauto wrapper — so
        the node is pure data: it can be pickled, walked, re-rendered and
        diffed without touching the UI Automation API, and it never holds a
        stale COM pointer to an element that has since vanished from the
        page (the use-after-free risk of retaining live trees in history).

        Every field a renderer's ``to_text`` handler pipeline reads during a
        walk (``depth``, ``control_type``, ``name``, ``rectangle``,
        ``visible``, ``enabled``, ``value``) is restored from the dict, so
        an offline tree feeds the SAME ``display_handlers`` a live tree
        does. ``rectangle`` is restored as a tuple to match the live
        ``_rect()`` shape geometry helpers expect. ``bold`` / ``italic``
        (captured via ``capture_text_attributes=True``) round-trip too.
        """
        if d.get("_truncated"):
            node = cls(element=None, control_type="_truncated",
                       name="[subtree truncated by dump_tree_json max_nodes]")
            node.parent = parent
            node.truncated = True  # type: ignore[attr-defined]
            return node
        rect = d.get("rectangle")
        node = cls(
            element=None,
            control_type=str(d.get("control_type", "")),
            name=str(d.get("name", "")),
            automation_id=str(d.get("automation_id", "")),
            class_name=str(d.get("class_name", "")),
            rectangle=tuple(rect) if rect else None,
            enabled=bool(d.get("enabled", True)),
            visible=bool(d.get("visible", True)),
            value=str(d.get("value", "") or ""),
            bold=d.get("bold"),
            italic=d.get("italic"),
        )
        node.parent = parent
        node.depth = int(d.get("depth", 0))
        node.truncated = False  # type: ignore[attr-defined]
        for cd in d.get("children", []) or []:
            node.children.append(cls.from_dict(cd, node))
        return node

    @property
    def is_leaf(self) -> bool:
        return not self.children

    @property
    def text(self) -> str:
        return self.name or ""

    def ancestors(self):
        """Parents up to the root, nearest first."""
        chain = []
        node = self.parent
        while node is not None:
            chain.append(node)
            node = node.parent
        return chain

    def path(self):
        """Control types from the root down to this node."""
        return tuple(n.control_type for n in reversed([self] + self.ancestors()))

    def click(self, **kwargs):
        """Delegate a click to the backing UIAWrapper, if present."""
        if self.element is None:
            raise RuntimeError("node has no backing UIA element")
        return self.element.click_input(**kwargs)

    def __repr__(self):
        return (f"UiaNode({self.control_type!r}, {str(self.name)[:30]!r}, "
                f"kids={len(self.children)}, {self.depth=}")


class UiaTree:
    """A materialized UIA element tree rooted at a single element.

    Build the snapshot from any pywinauto UIAWrapper (typically a Document
    wrapper from browser_util.get_active_browser_documents)::

        tree = UiaTree.build(doc_wrapper)

    The structure is captured eagerly via ``children()`` (direct children
    only) so parsing rules can ask structural questions offline without
    touching the live UI API again. By default, offscreen/invisible
    subtrees are skipped; pass ``include_invisible=True`` to keep all.

    Pass ``capture_text_attributes=True`` to additionally read UIA
    TextPattern bold/italic on every ``Text`` / ``Document`` / ``Edit``
    node that supports it (Windows-only; see module docstring).
    """

    def __init__(self, root, source=None):
        self.root = root
        self.source = source

    @classmethod
    def build(cls, wrapper, include_invisible=False,
              capture_text_attributes: bool = False):
        if isinstance(wrapper, UiaTree):
            return wrapper  # already-built snapshot (e.g. loaded offline)
        root = cls._build_node(wrapper, None, include_invisible,
                               capture_text_attributes)
        return cls(root, source=wrapper)

    @classmethod
    def _build_node(cls, wrapper, parent, include_invisible,
                    capture_text_attributes: bool = False):
        node = UiaNode.from_wrapper(wrapper, capture_text_attributes)
        node.parent = parent
        node.depth = parent.depth + 1 if parent is not None else 0
        try:
            kids = wrapper.children()
        except Exception:
            kids = []
        for kid in kids or []:
            # Note: Enable after checking how it works without
            # if not include_invisible:
            #     info = getattr(kid, "element_info", kid)
            #     if _get(info, "offscreen", False):
            #         continue

            child = cls._build_node(kid, node, include_invisible,
                                    capture_text_attributes)
            if include_invisible or child.visible:
                node.children.append(child)
        return node

    @classmethod
    def from_dict(cls, d: dict) -> "UiaTree":
        """Build an OFFLINE tree from a ``dump_tree_json`` dict (or the dict
        loaded from a JSON file).

        The resulting tree has no live wrappers anywhere (every
        ``UiaNode.element`` is ``None``) but is otherwise API-identical to a
        built tree: ``walk``, ``iter_control``, ``find``, ``dump`` and the
        renderer's ``to_text`` all work unchanged. Use this to re-render or
        re-diff a capture from its stored snapshot without re-attaching to
        the browser.
        """
        return cls(root=UiaNode.from_dict(d), source=d)

    @classmethod
    def from_json_file(cls, path: str | Path) -> "UiaTree":
        """Load a JSON dump written by ``dump_tree_json(..., path=...)`` (or
        ``UiaTree.to_json``) into an offline tree."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)

    def walk(self):
        """Depth-first, pre-order iteration over every node."""
        stack = [self.root]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    def iter_control(self, *control_types, visible_only=True):
        """Yield nodes whose control_type matches one of *control_types*.

        With no arguments, every (visible) node is yielded.
        """
        wanted = {ct.lower() for ct in control_types}
        for node in self.walk():
            if visible_only and not node.visible:
                continue
            if not wanted or node.control_type.lower() in wanted:
                yield node

    def find(self, where=None, **pred):
        """Return nodes matching all keyword filters.

        Supported keys: control_type, name, automation_id, class_name
        (compared case-insensitively). *where* is an arbitrary predicate.
        """
        def ok(node):
            if where is not None and not where(node):
                return False
            for k, v in pred.items():
                if str(_get(node, k, "")).lower() != str(v).lower():
                    return False
            return True
        return [n for n in self.walk() if ok(n)]

    def find_one(self, where=None, **pred):
        """Like find(), but return the first match or None."""
        hits = self.find(where=where, **pred)
        return hits[0] if hits else None

    def dump(self, max_nodes=2000):
        """Indentation outline of the tree, for logs and debugging."""
        lines = []
        for i, node in enumerate(self.walk()):
            if i >= max_nodes:
                lines.append("...(truncated)")
                break
            label = node.name[:60].replace("\n", " ")
            lines.append("  " * node.depth + "<{}> {!r}".format(node.control_type, label))
        return "\n".join(lines)

    def to_html(self):
        """Render the snapshot as a nested ul tree of data attributes."""
        def render(node):
            name = _html.escape(node.name[:80])
            inner = "".join(render(c) for c in node.children)
            box = "" if node.rectangle is None else str(node.rectangle)
            li = "<li data-ct={} data-name={} data-aid={} data-rect={}>".format(
                _html.escape(repr(node.control_type)),
                _html.escape(repr(name)),
                _html.escape(repr(node.automation_id)),
                _html.escape(repr(box)),
            )
            return li + (("<ul>" + inner + "</ul>") if inner else "") + "</li>"
        return "<ul>" + render(self.root) + "</ul>"

    def to_json(self, **kw):
        return dump_tree_json(self, **kw)


    def __repr__(self):
        total = sum(1 for _ in self.walk())
        return "UiaTree(root={} , nodes={})".format(self.root.control_type, total)


def _s(x, default=""):
    return default if x is None else str(x)


def dump_tree_json(
    tree: "UiaTree",
    *,
    indent: int | None = 2,
    include_rectangle: bool = True,
    include_value: bool = True,
    include_text_attributes: bool = True,
    max_nodes: int = 10_000,
    max_value_len: int = 2_000,
    ensure_ascii: bool = False,
    path: str | Path | None = None,
) -> str:
    """Serialize a UiaTree snapshot to JSON.

    Returns the JSON string and (optionally) writes it to *path*.

    Notes
    -----
    * ``parent`` and ``element`` are skipped on purpose: ``parent`` is
      cyclic, and ``element`` is a live pywinauto wrapper.
    * ``max_nodes`` bounds total nodes emitted; deeper nodes are replaced
      with ``{"_truncated": true}`` so the structure stays valid JSON.
    * ``max_value_len`` truncates the ``value`` field (Edit/Document
      ValuePattern text can be megabytes).
    * ``include_text_attributes`` emits ``bold`` / ``italic`` booleans on a
      node ONLY when that node is definitely bold or italic (``True``);
      non-emphasized / unknown nodes add zero bytes, and the downstream
      converter treats absent-bold/italic as "not emphasized".
    """
    budget = [max_nodes]

    def node_to_dict(node: "UiaNode") -> dict:
        if budget[0] <= 0:
            return {"_truncated": True}
        budget[0] -= 1

        d = {
            "control_type": _s(node.control_type),
            "name": _s(node.name),
            "automation_id": _s(node.automation_id),
            "class_name": _s(node.class_name),
            "enabled": bool(node.enabled),
            "visible": bool(node.visible),
            "depth": int(node.depth),
        }
        if include_rectangle:
            d["rectangle"] = list(node.rectangle) if node.rectangle else None
        if include_value and node.value:
            v = _s(node.value)
            if max_value_len and len(v) > max_value_len:
                v = v[:max_value_len] + f"... [{len(v) - max_value_len} chars omitted]"
            d["value"] = v
        if include_text_attributes:
            # Emit only definite-True markers: keeps the dump compact (one
            # short field per emphasized node) and makes absence mean
            # "not emphasized" unambiguously downstream.
            if node.bold is True:
                d["bold"] = True
            if node.italic is True:
                d["italic"] = True

        d["children"] = [node_to_dict(c) for c in node.children]
        return d


    payload = node_to_dict(tree.root)
    text = json.dumps(payload, indent=indent, ensure_ascii=ensure_ascii)
    if path is not None:
        Path(path).write_text(text, encoding="utf-8")
    return text
