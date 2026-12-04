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
