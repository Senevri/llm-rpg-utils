"""
observer.py

SiteObserver - A pollable, subscriptable observer for web site UI state.

Uses site_renderers to capture and render the UI Automation tree of a web site,
maintaining a history of captures with change tracking between snapshots.
"""

from __future__ import annotations

import time
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Generic, Iterator, List, Optional, TypeVar, Union
from difflib import SequenceMatcher, unified_diff

from windows_automation import UiaTree
from site_renderers import DefaultRenderer, ChatGptRenderer, GeminiRenderer, DeepSeekRendererV2
from claude_renderer import ClaudeRenderer
from browser_util import find_browser, get_window_documents
from custom_logger import get_custom_logger

import logging
logger = get_custom_logger(__file__, __name__, level=logging.DEBUG)

# Type variable for renderer classes
RendererType = TypeVar("RendererType", bound=DefaultRenderer)


@dataclass
class Capture:
    """A single captured snapshot of a site's rendered state."""
    index: int
    timestamp: datetime
    raw_text: str
    renderer_name: str
    tree: Optional[UiaTree] = None
    metadata: dict = field(default_factory=dict)

    def __str__(self) -> str:
        return f"Capture[{self.index}] @ {self.timestamp.isoformat()} ({self.renderer_name})"

    def __repr__(self) -> str:
        return (f"Capture(index={self.index}, timestamp={self.timestamp.isoformat()}, "
                f"renderer={self.renderer_name}, chars={len(self.raw_text)})")


@dataclass
class Change:
    """Represents a change between two captures."""
    added: List[str] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)
    unchanged: List[str] = field(default_factory=list)
    similarity_ratio: float = 0.0

    @property
    def has_changes(self) -> bool:
        return len(self.added) > 0 or len(self.removed) > 0

    def summary(self) -> str:
        """Return a human-readable summary of changes."""
        if not self.has_changes:
            return "No changes"
        parts = []
        if self.added:
            parts.append(f"+{len(self.added)} lines")
        if self.removed:
            parts.append(f"-{len(self.removed)} lines")
        return f"Changes: {', '.join(parts)} (similarity: {self.similarity_ratio:.2%})"

    def unified_diff(self, from_label: str = "previous", to_label: str = "current") -> str:
        """Generate a unified diff string."""
        return "".join(unified_diff(
            self.removed, self.added,
            fromfile=from_label, tofile=to_label,
            lineterm=""
        ))


class SiteObserver(Generic[RendererType]):
    """
    A pollable, subscriptable observer for web site UI state.

    Captures snapshots of a web site's UI Automation tree using a specified
    renderer, maintains a history of captures, and provides change tracking
    between any two captures.

    Usage:
        observer = SiteObserver(browser_name="chrome", renderer=ChatGptRenderer)
        observer.start_polling(interval=5.0)
        # ... later ...
        latest = observer[-1]  # Get most recent capture
        diff = observer.diff(-2, -1)  # Compare last two captures
        observer.stop_polling()
    """

    # Built-in renderer mapping
    RENDERERS = {
        "default": DefaultRenderer,
        "chatgpt": ChatGptRenderer,
        "gemini": GeminiRenderer,
        "claude": ClaudeRenderer,
        "deepseek": DeepSeekRendererV2,
    }

    def __init__(
        self,
        browser_name: str,
        renderer: Union[str, type[DefaultRenderer]] = "default",
        max_history: int = 100,
        include_invisible: bool = False,
        capture_callback: Optional[Callable[[Capture], None]] = None,
    ):
        """
        Initialize the SiteObserver.

        Args:
            browser_name: Name of the browser to attach to (e.g., "chrome", "firefox", "thorium")
            renderer: Renderer class or name ("default", "chatgpt", "gemini", "claude")
            max_history: Maximum number of captures to keep in memory
            include_invisible: Whether to include invisible UIA elements in capture
            capture_callback: Optional callback fired on each successful capture
        """
        self.browser_name = browser_name
        self.max_history = max_history
        self.include_invisible = include_invisible
        self.capture_callback = capture_callback

        # Resolve renderer
        if isinstance(renderer, str):
            renderer_key = renderer.lower()
            if renderer_key not in self.RENDERERS:
                raise ValueError(f"Unknown renderer: {renderer}. Available: {list(self.RENDERERS.keys())}")
            self.renderer_class = self.RENDERERS[renderer_key]
            self.renderer_name = renderer_key
        else:
            self.renderer_class = renderer
            self.renderer_name = renderer.__name__

        # State
        self._captures: List[Capture] = []
        self._lock = threading.RLock()
        self._polling = False
        self._poll_thread: Optional[threading.Thread] = None
        self._poll_interval: float = 1.0
        self._stop_event = threading.Event()
        self._browser_handle = None

        logger.info(f"SiteObserver initialized: browser={browser_name}, renderer={self.renderer_name}")

    def __len__(self) -> int:
        """Return number of captures in history."""
        with self._lock:
            return len(self._captures)

    def __getitem__(self, key: Union[int, slice]) -> Union[Capture, List[Capture]]:
        """Access captures by index or slice (supports negative indices)."""
        with self._lock:
            return self._captures[key]

    def __iter__(self) -> Iterator[Capture]:
        """Iterate over captures in chronological order."""
        with self._lock:
            return iter(self._captures)

    def __reversed__(self) -> Iterator[Capture]:
        """Iterate over captures in reverse chronological order."""
        with self._lock:
            return reversed(self._captures)

    def __contains__(self, item: Capture) -> bool:
        """Check if a capture is in history."""
        with self._lock:
            return item in self._captures

    def __repr__(self) -> str:
        with self._lock:
            return (f"SiteObserver(browser={self.browser_name!r}, "
                    f"renderer={self.renderer_name!r}, captures={len(self._captures)})")

    # ------------------------------------------------------------------------
    # Capture operations
    # ------------------------------------------------------------------------

    def capture(self) -> Capture:
        """
        Perform a single capture of the current site state.

        Returns:
            The new Capture object.

        Raises:
            RuntimeError: If browser cannot be found or documents cannot be retrieved.
        """
        docs = None
        # Find/attach to browser
        try:
            docs = get_window_documents(self._browser_handle)
        except Exception:
            self._browser_handle = find_browser(self.browser_name)
            if self._browser_handle is None:
                raise RuntimeError(f"Could not find browser: {self.browser_name}")
            docs = get_window_documents(self._browser_handle)

        logger.info(f"Browser title: {self._browser_handle.title}")
        if not docs:
            # Get documents
            docs = get_window_documents(self._browser_handle)
        if not docs:
            raise RuntimeError(f"No documents found for browser: {self.browser_name}")

        # Build UIA trees
        trees = [UiaTree.build(
            d,
            capture_text_attributes=True,
            include_invisible=self.include_invisible) for d in docs]

        # Render to text
        raw_text = self.renderer_class.to_text(docs)

        # Create capture
        with self._lock:
            index = len(self._captures)
            capture = Capture(
                index=index,
                timestamp=datetime.now(),
                raw_text=raw_text,
                renderer_name=self.renderer_name,
                tree=trees[0] if trees else None,  # Store first tree for reference
                metadata={
                    "browser": self.browser_name,
                    "doc_count": len(docs),
                    "tree_nodes": sum(1 for _ in trees[0].walk()) if trees else 0,
                }
            )

            self._captures.append(capture)

            # Trim history if needed
            if len(self._captures) > self.max_history:
                # Remove oldest, re-index
                self._captures.pop(0)
                for i, c in enumerate(self._captures):
                    c.index = i

            logger.debug(f"Captured {capture}")

        # Fire callback
        if self.capture_callback:
            try:
                self.capture_callback(capture)
            except Exception as e:
                logger.warning(f"Capture callback failed: {e}")

        return capture

    def capture_nowait(self) -> Optional[Capture]:
        """
        Non-blocking capture attempt. Returns None if capture fails.

        Useful for polling loops where you don't want exceptions to stop the loop.
        """
        try:
            return self.capture()
        except Exception as e:
            logger.exception(f"Capture failed (non-blocking): {e}")
            return None

    def latest(self) -> Optional[Capture]:
        """Get the most recent capture, or None if no captures exist."""
        with self._lock:
            return self._captures[-1] if self._captures else None

    def get(self, index: int) -> Optional[Capture]:
        """Get capture by index, returning None if out of bounds."""
        with self._lock:
            if -len(self._captures) <= index < len(self._captures):
                return self._captures[index]
            return None

    def clear(self) -> int:
        """Clear all captures. Returns number of captures that were removed."""
        with self._lock:
            count = len(self._captures)
            self._captures.clear()
            logger.info(f"Cleared {count} captures")
            return count

    # ------------------------------------------------------------------------
    # Change tracking / diff
    # ------------------------------------------------------------------------

    def diff(
        self,
        from_idx: int = -2,
        to_idx: int = -1,
        *,
        line_based: bool = True,
        context_lines: int = 3,
    ) -> Change:
        """
        Compute the difference between two captures.

        Args:
            from_idx: Index of the "from" capture (default: second to last)
            to_idx: Index of the "to" capture (default: last)
            line_based: If True, diff by lines; if False, diff by characters
            context_lines: Number of context lines for unified diff

        Returns:
            Change object with added, removed, unchanged lines and similarity ratio.
        """
        with self._lock:
            from_capture = self._get_capture_by_index(from_idx)
            to_capture = self._get_capture_by_index(to_idx)

        if from_capture is None or to_capture is None:
            raise IndexError("One or both capture indices out of range")

        # Split into lines or characters
        if line_based:
            from_lines = from_capture.raw_text.splitlines(keepends=True)
            to_lines = to_capture.raw_text.splitlines(keepends=True)
        else:
            from_lines = list(from_capture.raw_text)
            to_lines = list(to_capture.raw_text)

        # Use SequenceMatcher for diff
        matcher = SequenceMatcher(None, from_lines, to_lines, autojunk=False)

        added = []
        removed = []
        unchanged = []

        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                unchanged.extend(from_lines[i1:i2])
            elif tag == "delete":
                removed.extend(from_lines[i1:i2])
            elif tag == "insert":
                added.extend(to_lines[j1:j2])
            elif tag == "replace":
                removed.extend(from_lines[i1:i2])
                added.extend(to_lines[j1:j2])

        similarity = matcher.ratio()

        return Change(
            added=added,
            removed=removed,
            unchanged=unchanged,
            similarity_ratio=similarity,
        )

    def diff_summary(
        self,
        from_idx: int = -2,
        to_idx: int = -1,
    ) -> str:
        """Get a human-readable summary of changes between two captures."""
        change = self.diff(from_idx, to_idx)
        return change.summary()

    def diff_unified(
        self,
        from_idx: int = -2,
        to_idx: int = -1,
        from_label: str = "previous",
        to_label: str = "current",
    ) -> str:
        """Get a unified diff string between two captures."""
        change = self.diff(from_idx, to_idx)
        return change.unified_diff(from_label, to_label)

    def has_changed(self, from_idx: int = -2, to_idx: int = -1, threshold: float = 0.99) -> bool:
        """
        Check if there are significant changes between two captures.

        Args:
            from_idx: Index of the "from" capture
            to_idx: Index of the "to" capture
            threshold: Similarity threshold (0-1). Below this = changed.

        Returns:
            True if similarity is below threshold (i.e., significant change).
        """
        change = self.diff(from_idx, to_idx)
        return change.similarity_ratio < threshold

    def _get_capture_by_index(self, index: int) -> Optional[Capture]:
        """Internal: get capture by index with bounds checking."""
        if -len(self._captures) <= index < len(self._captures):
            return self._captures[index]
        return None

    # ------------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------------

    def start_polling(self, interval: float = 5.0, daemon: bool = True) -> None:
        """
        Start background polling for captures.

        Args:
            interval: Seconds between captures
            daemon: Whether the polling thread should be a daemon thread
        """
        with self._lock:
            if self._polling:
                logger.warning("Polling already started")
                return

            self._poll_interval = interval
            self._stop_event.clear()
            self._polling = True

            self._poll_thread = threading.Thread(
                target=self._poll_loop,
                name=f"SiteObserver-{self.browser_name}",
                daemon=daemon,
            )
            self._poll_thread.start()
            logger.info(f"Started polling: interval={interval}s")

    def stop_polling(self, timeout: Optional[float] = 5.0) -> bool:
        """
        Stop background polling.

        Args:
            timeout: Maximum time to wait for thread to stop

        Returns:
            True if stopped cleanly, False if timeout.
        """
        with self._lock:
            if not self._polling:
                return True

            self._polling = False
            self._stop_event.set()

        if self._poll_thread and self._poll_thread.is_alive():
            self._poll_thread.join(timeout=timeout)
            if self._poll_thread.is_alive():
                logger.warning("Polling thread did not stop in time")
                return False

        logger.info("Stopped polling")
        return True

    def _poll_loop(self) -> None:
        """Background polling loop."""
        while not self._stop_event.is_set():
            start = time.time()

            # Attempt capture
            self.capture_nowait()

            # Sleep for remaining interval
            elapsed = time.time() - start
            sleep_time = max(0, self._poll_interval - elapsed)

            # Wait with stop event check
            self._stop_event.wait(sleep_time)

    @property
    def is_polling(self) -> bool:
        """Check if polling is active."""
        return self._polling

    # ------------------------------------------------------------------------
    # Convenience methods
    # ------------------------------------------------------------------------

    def get_text(self, index: int = -1) -> Optional[str]:
        """Get the raw rendered text of a capture."""
        capture = self.get(index)
        return capture.raw_text if capture else None

    def get_tree(self, index: int = -1) -> Optional[UiaTree]:
        """Get the UIA tree of a capture."""
        capture = self.get(index)
        return capture.tree if capture else None

    def search(self, query: str, index: int = -1, case_sensitive: bool = False) -> List[int]:
        """
        Search for a query string in a capture's text.

        Returns:
            List of line numbers (0-based) where the query was found.
        """
        capture = self.get(index)
        if not capture:
            return []

        text = capture.raw_text
        if not case_sensitive:
            text = text.lower()
            query = query.lower()

        lines = text.splitlines()
        return [i for i, line in enumerate(lines) if query in line]

    def wait_for_change(
        self,
        from_idx: int = -1,
        timeout: float = 30.0,
        poll_interval: float = 1.0,
        threshold: float = 0.99,
    ) -> Optional[Change]:
        """
        Wait for a significant change from a baseline capture.

        Args:
            from_idx: Baseline capture index (default: latest)
            timeout: Maximum time to wait
            poll_interval: How often to check
            threshold: Similarity threshold for "significant" change

        Returns:
            Change object if change detected, None if timeout.
        """
        baseline = self.get(from_idx)
        if not baseline:
            return None

        start = time.time()
        while time.time() - start < timeout:
            if not self._polling:
                # Do a one-off capture
                self.capture_nowait()

            latest = self.latest()
            if latest and latest.index != baseline.index:
                change = self.diff(baseline.index, latest.index)
                if change.similarity_ratio < threshold:
                    return change

            time.sleep(poll_interval)

        return None

    def export_history(self, path: str, format: str = "json") -> None:
        """
        Export capture history to a file.

        Args:
            path: Output file path
            format: "json" or "text"
        """
        import json
        from pathlib import Path

        with self._lock:
            captures_data = []
            for c in self._captures:
                captures_data.append({
                    "index": c.index,
                    "timestamp": c.timestamp.isoformat(),
                    "renderer": c.renderer_name,
                    "text_length": len(c.raw_text),
                    "metadata": c.metadata,
                    "text": c.raw_text if format == "json" else None,
                })

        Path(path).write_text(
            json.dumps(captures_data, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )
        logger.info(f"Exported {len(captures_data)} captures to {path}")


# ---------------------------------------------------------------------------
# Convenience functions
# ---------------------------------------------------------------------------

def create_observer(
    browser_name: str,
    site: str = "auto",
    **kwargs
) -> SiteObserver:
    """
    Factory function to create a SiteObserver with site-appropriate renderer.

    Args:
        browser_name: Browser to attach to
        site: Site hint ("chatgpt", "gemini", "claude", "auto", or "default")
        **kwargs: Additional arguments passed to SiteObserver

    Returns:
        Configured SiteObserver instance.
    """
    site = site.lower()

    if site == "auto":
        # Try to infer from browser name
        browser_lower = browser_name.lower()
        if "chrome" in browser_lower or "chromium" in browser_lower or "thorium" in browser_lower:
            # Could be any, default to chatgpt as common
            site = "chatgpt"
        elif "firefox" in browser_lower:
            site = "default"
        else:
            site = "default"

    renderer_map = {
        "chatgpt": "chatgpt",
        "gemini": "gemini",
        "claude": "claude",
        "deepseek": "deepseek",
        "default": "default",
    }

    renderer = renderer_map.get(site, "default")
    return SiteObserver(browser_name=browser_name, renderer=renderer, **kwargs)


# ---------------------------------------------------------------------------
# Example usage / testing
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    # Simple test
    if len(sys.argv) > 1:
        browser = sys.argv[1]
    else:
        browser = "thorium"

    print(f"Testing SiteObserver with browser: {browser}")

    # Create observer
    observer = create_observer(browser, site="chatgpt", max_history=10)

    # Do a few captures
    print("Capturing...")
    for i in range(3):
        cap = observer.capture()
        print(f"  {cap}")
        time.sleep(1)

    # Show history
    print(f"\nHistory ({len(observer)} captures):")
    for cap in observer:
        print(f"  {cap}")

    # Test diff
    if len(observer) >= 2:
        print("\nDiff between last two captures:")
        change = observer.diff(-2, -1)
        print(f"  {change.summary()}")
        if change.has_changes:
            print("  Added:")
            for line in change.added[:5]:
                print(f"    + {line.rstrip()}")
            print("  Removed:")
            for line in change.removed[:5]:
                print(f"    - {line.rstrip()}")

    # Test subscripting
    print(f"\nSubscripting tests:")
    print(f"  observer[0]: {observer[0]}")
    print(f"  observer[-1]: {observer[-1]}")
    print(f"  observer[0:2]: {observer[0:2]}")

    print("\nDone!")