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
"""

from __future__ import annotations

import html as _html
from typing import Any, Callable, Iterator, List, Optional, Tuple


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

class UiaNode:
    """Snapshot of one UIA element plus its position in the tree.

    UIA properties are read once, at build time, so the tree can be
    walked repeatedly without round-trips into the UIAutomation API.
    The pywinauto UIAWrapper is kept on ``.element`` for actions.
    """

    def __init__(self, element, control_type="", name="", automation_id="",
                 class_name="", rectangle=None, enabled=True, visible=True, value:object|Any=""):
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
        self.value:object | Any = value

    @classmethod
    def from_wrapper(cls, wrapper):
        info = getattr(wrapper, "element_info", wrapper)
        control_type = _get(info, "control_type", "")
        value = ""
        if control_type.lower() in ("edit", "document"):
            value = _read_value(wrapper) or ""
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
        )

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
    """

    def __init__(self, root, source=None):
        self.root = root
        self.source = source

    @classmethod
    def build(cls, wrapper, include_invisible=False):
        if isinstance(wrapper, UiaTree):
            return wrapper  # already-built snapshot (e.g. loaded offline)
        root = cls._build_node(wrapper, None, include_invisible)
        return cls(root, source=wrapper)

    @classmethod
    def _build_node(cls, wrapper, parent, include_invisible):
        node = UiaNode.from_wrapper(wrapper)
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

            child = cls._build_node(kid, node, include_invisible)
            if include_invisible or child.visible:
                node.children.append(child)
        return node

    def walk(self):
        """Depth-first, pre-order iteration over every node."""
        stack = [self.root]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    def iter_control(self, *control_types, visible_only=True):
        """Yield nodes whose control_type matches one of *control_types.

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


import json
from pathlib import Path


def _s(x, default=""):
    return default if x is None else str(x)


def dump_tree_json(
    tree: "UiaTree",
    *,
    indent: int | None = 2,
    include_rectangle: bool = True,
    include_value: bool = True,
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

        d["children"] = [node_to_dict(c) for c in node.children]
        return d


    payload = node_to_dict(tree.root)
    text = json.dumps(payload, indent=indent, ensure_ascii=ensure_ascii)
    if path is not None:
        Path(path).write_text(text, encoding="utf-8")
    return text