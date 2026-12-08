"""
Claude-specific renderer for UIA tree dumps.
Extracts conversation messages from Claude's web UI.
"""

import html
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple
from windows_automation import UiaNode, UiaTree
from custom_logger import get_custom_logger

logger = get_custom_logger(__file__, __name__)

# Role markers
USER_TAG = "[User]"
ASSISTANT_TAG = "[Assistant]"

# UI chrome to filter out
CLAUDE_CHROME_BUTTONS = {
    "Hide sidebar",
    "New",
    "Search",
    "Create project",
    "Projects",
    "Artifacts",
    "Code Upgrade",
    "Plugins",
    "Pinned",
    "Chats and tasks",
    "Group and sort",
    "View all",
    "Get apps and extensions",
    "Photon Girl RPG campaign migration document, rename chat",
    "More options for Photon Girl RPG campaign migration document",
    "Free plan",
    "Upgrade",
    "Dismiss upgrade banner",
    "Share",
    "Side panel",
    "Load earlier messages",
    "Show message actions",
    "Show more",
    "Retry",
    "Edit",
    "Copy",
    "Copy message",
    "Read aloud",
    "Good response",
    "Bad response",
}

CLAUDE_CHROME_TEXTS = {
    "Use the up and down arrow keys to move between messages.",
    "Elissa Sofia · Free",
    "Elissa Sofia",
    "Free",
    "·",
    "Resize sidebar",
    "Page tools",
    "Navigation",
    "Sidebar",
    "Claude",
    "Message actions",
    "Oct 11",
    "As we enter the new year, take a moment to review your privacy settings in Claude. You can update them anytime.",
}

# Markers that indicate message boundaries
TURN_MARKERS = {"IC:", "OOC:"}


@dataclass
class _RenderState:
    elems: List[str] = field(default_factory=list)
    indent: str = ""
    in_list: int = -1
    in_code: int = -1
    in_ad: bool = False
    end: bool = False
    code_str: str = ""
    role: str = ""
    line_tolerance: int = 0
    skip_depth: int = -1
    current_message_num: int = 0
    in_message: bool = False
    message_buffer: List[str] = field(default_factory=list)


HandlerResult = Tuple[Optional[UiaNode], Optional[str]]
DisplayHandler = Callable[[_RenderState, Optional[UiaNode], UiaNode], HandlerResult]


def _bottom_y(node: Optional[UiaNode], fallback: int = 0) -> int:
    if node is None or node.rectangle is None:
        return fallback
    return node.rectangle[3]


def same_y_line(a: Optional[UiaNode], b: Optional[UiaNode], tol: int = 2) -> bool:
    """True when two nodes share roughly the same bottom Y coordinate."""
    if a is None or b is None or a.rectangle is None or b.rectangle is None:
        return False
    return abs(a.rectangle[3] - b.rectangle[3]) <= tol


def default_indent_handler(state, prev, leaf) -> HandlerResult:
    if prev and prev.depth > leaf.depth and state.in_list < 0:
        state.elems.append("\n")
    return leaf, None


def simpleButtonHandler(state, prev, leaf):
    if leaf.control_type == "Button":
        leaf.name = f"|{leaf.name}|"
    return leaf, None


def claude_chrome_filter(state: _RenderState, prev: Optional[UiaNode], leaf: UiaNode) -> HandlerResult:
    """Filter out Claude UI chrome elements."""
    if leaf is None:
        return None, None

    name_clean = leaf.name.strip()

    # Filter known chrome buttons
    if leaf.control_type == "Button" and name_clean in CLAUDE_CHROME_BUTTONS:
        return None, None

    # Filter known chrome text
    if name_clean in CLAUDE_CHROME_TEXTS:
        return None, None

    # Filter MenuItem, StatusBar, Separator (usually chrome)
    if leaf.control_type in ("MenuItem", "StatusBar", "Separator"):
        return None, None

    # Filter Hyperlinks in sidebar (navigation)
    if leaf.control_type == "Hyperlink" and prev and prev.control_type == "List":
        return None, None

    # Filter List/ListItem in sidebar
    if leaf.control_type in ("List", "ListItem") and leaf.depth <= 4:
        # Check if it's in the sidebar by looking at rectangle x position
        if leaf.rectangle and leaf.rectangle[0] < 1200:  # sidebar is on the left
            return None, None

    # Filter Group containers that are just layout
    if leaf.control_type == "Group" and not leaf.name.strip():
        # Only keep main-content group
        if leaf.automation_id != "main-content":
            return None, None

    # Filter ToolBar
    if leaf.control_type == "ToolBar":
        return None, None

    # Filter Document that is the main page title
    if leaf.control_type == "Document" and "Claude" in leaf.name and leaf.depth == 0:
        return None, None

    return leaf, None


def claude_message_handler(state: _RenderState, prev: Optional[UiaNode], leaf: UiaNode) -> HandlerResult:
    """Handle message Documents and their content."""
    if leaf is None:
        return None, None

    name_clean = leaf.name.strip()

    # Detect message Documents (e.g., "Message 112 of 140")
    if leaf.control_type == "Document" and name_clean.startswith("Message ") and " of " in name_clean:
        # If we were in a message, flush it
        if state.in_message and state.message_buffer:
            state.elems.append("\n".join(state.message_buffer))
            state.message_buffer = []

        # Parse message number
        try:
            parts = name_clean.split()
            state.current_message_num = int(parts[1])
        except (IndexError, ValueError):
            state.current_message_num = 0

        state.in_message = True
        state.role = ""  # Will be determined by content
        return None, None  # Don't render the "Message X of Y" label

    # Handle text content within messages
    if state.in_message and leaf.control_type == "Text":
        if name_clean == "IC:":
            if state.role == "Assistant":
                # Previous message was assistant, start new user message
                if state.message_buffer:
                    state.elems.append(f"\n{USER_TAG}\n" + "\n".join(state.message_buffer))
                    state.message_buffer = []
            state.role = "User"
            return None, None  # Don't render "IC:" itself
        elif name_clean == "OOC:":
            state.role = "User"  # OOC is also user
            state.message_buffer.append("\n[OOC]")
            return None, None
        elif name_clean == "Message collapsed":
            state.message_buffer.append("[Message collapsed]")
            return None, None
        elif name_clean:
            state.message_buffer.append(name_clean)
        return None, None

    # Handle buttons within messages (Show message actions, Show more)
    if state.in_message and leaf.control_type == "Button":
        if name_clean in ("Show message actions", "Show more", "Retry", "Edit", "Copy", "Copy message", "Read aloud", "Good response", "Bad response"):
            return None, None

    # Detect end of message (next message Document or end of main content)
    if state.in_message and leaf.control_type == "Document" and name_clean.startswith("Message ") and " of " in name_clean:
        # Flush current message
        if state.message_buffer:
            tag = ASSISTANT_TAG if state.role == "Assistant" else USER_TAG
            state.elems.append(f"\n{tag}\n" + "\n".join(state.message_buffer))
            state.message_buffer = []
        # Let the message handler above process the new message
        return leaf, None

    return leaf, None


def claude_code_handler(state: _RenderState, prev: Optional[UiaNode], leaf: UiaNode) -> HandlerResult:
    """Handle code blocks in Claude messages."""
    if leaf is None:
        return None, None

    # Look for code-related patterns in text
    if state.in_message and leaf.control_type == "Text":
        name_clean = leaf.name.strip()
        # Claude often renders code in Edit controls or with specific markers
        # This is a placeholder for more sophisticated code detection
        pass

    return leaf, None


class DefaultRenderer:
    display_handlers: List[DisplayHandler] = [default_indent_handler]
    text_parsers: List[Callable] = []

    @classmethod
    def _handlers(cls) -> List[DisplayHandler]:
        return list(cls.display_handlers)

    @classmethod
    def to_text(cls, docs: list, display: str = "CTRL") -> str:
        state = _RenderState()
        trees = [UiaTree.build(d) for d in docs]

        prev_y = 0
        prev: Optional[UiaNode] = None
        extra: Optional[str] = None
        first_node = True

        for branch in trees:
            for leaf in branch.walk():
                if state.skip_depth >= 0:
                    if leaf.depth > state.skip_depth:
                        continue
                    state.skip_depth = -1

                state.indent = "  " * leaf.depth

                current: Optional[UiaNode] = leaf

                for dh in cls._handlers():
                    if not current:
                        break
                    current, _extra = dh(state, prev, current)
                    assert_out = ("ASSERT", dh.__name__, type(current))
                    assert current is None or isinstance(current, UiaNode), assert_out
                    assert current is None or isinstance(current.name, str), assert_out

                    if _extra:
                        extra = _extra
                    if current is None:
                        logger.debug(("break", dh.__name__))
                        break

                if current is None:
                    extra = None
                    prev = leaf
                    continue

                if extra:
                    state.elems.append(f"<{extra}>")
                    extra = None

                leaf_y = _bottom_y(current, prev_y)

                if current.control_type == "List":
                    state.elems.append(f"\n{state.indent}")
                    state.in_list = current.depth + 1
                elif state.in_list > 0 and current.depth < state.in_list:
                    state.in_list = -1
                    state.elems.append("\n")

                # Geometry-based newline logic
                if prev:
                    y_changed = not same_y_line(prev, current, tol=state.line_tolerance)
                    type_changed = prev.control_type != current.control_type
                    if y_changed or type_changed:
                        state.elems.append(f"\n{state.indent}")

                elif first_node and current.depth > 0:
                    state.elems.append(f"\n{state.indent}")

                prev_y = leaf_y
                first_node = False

                if current.visible:
                    if prev and current.name and prev.name == current.name:
                        logger.debug(f"appending {current.name}")
                    state.elems.append(current.name)
                else:
                    state.elems.append(f"({current.name}) ")

                if not current.enabled and not current.visible:
                    state.elems.append("!!!")
                prev = current

            # Flush any remaining message at end of tree
            if state.in_message and state.message_buffer:
                tag = ASSISTANT_TAG if state.role == "Assistant" else USER_TAG
                state.elems.append(f"\n{tag}\n" + "\n".join(state.message_buffer))
                state.message_buffer = []

            if state.in_code > 0:
                state.elems.append("\n```\n")
            state.in_code = -1

        text = "".join(state.elems)

        for parser in cls.text_parsers:
            text = parser(text)
        return text


def claude_text_parser(text: str) -> str:
    """Post-process text to clean up Claude-specific formatting."""
    # Fix multiple newlines
    import re
    text = re.sub(r'\n{3,}', '\n\n', text)

    # Ensure role tags are on their own lines
    text = text.replace(f"{USER_TAG}{USER_TAG}", USER_TAG)
    text = text.replace(f"{ASSISTANT_TAG}{ASSISTANT_TAG}", ASSISTANT_TAG)

    # Clean up any remaining chrome
    lines = text.split('\n')
    cleaned = []
    for line in lines:
        stripped = line.strip()
        if stripped in CLAUDE_CHROME_TEXTS:
            continue
        if stripped in CLAUDE_CHROME_BUTTONS:
            continue
        cleaned.append(line)

    return '\n'.join(cleaned)


class ClaudeRenderer(DefaultRenderer):
    """Renderer for Claude web UI conversation trees."""
    display_handlers = [
        claude_chrome_filter,
        claude_message_handler,
        claude_code_handler,
        default_indent_handler,
        simpleButtonHandler,
    ]

    text_parsers = [
        claude_text_parser,
    ]


# Convenience function
def render_claude(docs: list) -> str:
    """Render Claude conversation from UIA tree dump."""
    return ClaudeRenderer.to_text(docs)