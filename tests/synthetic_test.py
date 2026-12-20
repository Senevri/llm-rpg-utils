"""Synthetic test to understand the newline and indentation issue in site_renderers.py"""

from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

# Mock UiaNode class to simulate the tree structure
@dataclass
class MockUiaNode:
    control_type: str
    name: str
    depth: int
    rectangle: tuple = (0, 0, 100, 20)
    enabled: bool = True
    visible: bool = True
    children: List['MockUiaNode'] = field(default_factory=list)
    parent: Optional['MockUiaNode'] = None

    def __post_init__(self):
        for child in self.children:
            child.parent = self

@dataclass
class MockUiaTree:
    root: MockUiaNode

    @classmethod
    def build(cls, root):
        return cls(root)

    def walk(self):
        stack = [self.root]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))

# Copy the relevant code from site_renderers.py (UPDATED VERSION)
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

HandlerResult = Tuple[Optional[MockUiaNode], Optional[str]]
DisplayHandler = Callable[[_RenderState, Optional[MockUiaNode], MockUiaNode], HandlerResult]

def _bottom_y(node: Optional[MockUiaNode], fallback: int = 0) -> int:
    if node is None or node.rectangle is None:
        return fallback
    return node.rectangle[3]

def same_y_line(a: Optional[MockUiaNode], b: Optional[MockUiaNode], tol: int = 2) -> bool:
    if a is None or b is None or a.rectangle is None or b.rectangle is None:
        return False
    return abs(a.rectangle[3] - b.rectangle[3]) <= tol

def default_indent_handler(state, prev, leaf) -> HandlerResult:
    # List handlers do their own thing
    if prev and prev.depth > leaf.depth and state.in_list < 0:
        leaf.name = f"\n{leaf.name.lstrip('\n')}"
    # Don't add newlines here - let the main loop handle geometry-based newlines
    return leaf, None

CHATGPT_CHROME_BUTTONS = [
    "Copy message", "Share prompt", "Edit message", "Read aloud",
    "Dismiss rating prompt", "Add files and more", "Claim offer",
    "Pin chat", "Unpin chat", "Show more", "Enable word wrap",
    "Copy code", "Run code", "Copy", "Share"
]

MD_CODES = ["Python", "Javascript"]

def chatgpt_code_handler(state, prev, leaf):
    if state.role == "User":
        # Handle user code
        if "```" in leaf.name:
            leaf.name = leaf.name.replace("```", "\n``` ")
        if prev and "```" in prev.name and leaf.name not in MD_CODES:
            leaf.name = f"\n{leaf.name}"

    # Handle chatgpt code
    if state.role == "Assistant":
        pass # No special handling?
    if state.in_code and state.in_code > 0:
        # Calculate relative indent based on code block depth vs current depth
        relative_indent = "  " * max(0, state.in_code - len(state.indent)//2)

    if leaf.control_type == "Edit" and leaf.name.strip() == "Edit code":
        state.in_code = leaf.depth
        # Don't include the language label in the code block opening
        leaf.name = f"```{state.code_str}\n"
        state.code_str = ""

    # When inside a code block, preserve the code content with proper indentation
    # The main loop will add the indent, so we don't prepend it here
    if state.in_code > 0 and leaf.depth >= state.in_code and leaf.control_type == "Text":
        # Don't add indent here - the main loop handles it based on geometry
        pass

    if state.in_code > 0 and leaf.depth < state.in_code:
        leaf.name = f"```\n\n{leaf.name}"
        state.in_code = -1
    return leaf, None

def chatgpt_handler(state: _RenderState, prev: Optional[MockUiaNode], leaf: Optional[MockUiaNode]) -> HandlerResult:
    if leaf is None or state.end:
        return None, None

    for _str in (
        "ChatGPT can make mistakes. Check important info.",
        "Latest response",
        "Ask ChatGPT",
        "New chat in"
    ):
        if _str in leaf.name:
            return None, None

    if leaf.name in MD_CODES:
        state.code_str = leaf.name
        # Don't render the language label as separate text - it's used in code block
        return None, None

    default_buttons = CHATGPT_CHROME_BUTTONS

    if leaf.name.strip() in default_buttons:
        pass

    if leaf.control_type == "Button":
        if leaf.name.strip() in default_buttons:
            return None, None
        leaf.name = f" |{leaf.name}| "

    if leaf.control_type == "Hyperlink":
        state.in_ad = True

    if state.in_ad:
        if leaf.name == "Ad options" or leaf.control_type in ("Text", "Statusbar"):
            state.in_ad = False
        else:
            return None, None

    if leaf.name == "Ad options":
        leaf.name = "\n---\n"
    if leaf.control_type == "Separator":
        leaf.name = "\n\n---\n\n"
    if leaf.name == "ChatGPT said:":
        leaf.name = "[Assistant]:\n"
        state.role = "Assistant"
        return leaf, None
    if prev:
        pass
    if (leaf.name == "Sinä sanoit"
        or isinstance(prev, MockUiaNode) and prev.name.strip() == "Conversation<"):
        leaf.name = f"[User]:\n{leaf.name}"
        state.role = "User"
        return leaf, None
    if leaf.name.strip() == "Conversation":
        leaf.name = f"[User]:\n"
        state.role = "User"
        return leaf, None
    if leaf.control_type in ("MenuItem", "Image"):
        return None, None

    # Don't add newlines here - main loop handles geometry-based newlines
    return leaf, None

class DefaultRenderer:
    display_handlers: List[DisplayHandler] = [default_indent_handler]

    @classmethod
    def _handlers(cls) -> List[DisplayHandler]:
        return list(cls.display_handlers)

    @classmethod
    def to_text(cls, docs: list, display: str = "CTRL") -> str:
        state = _RenderState()
        trees = [MockUiaTree.build(d) for d in docs]

        prev_y = 0
        prev: Optional[MockUiaNode] = None
        extra: Optional[str] = None
        first_node = True

        for branch in trees:
            for leaf in branch.walk():
                state.indent = "  " * leaf.depth

                current: Optional[MockUiaNode] = leaf

                for dh in cls._handlers():
                    if not current:
                        break
                    current, _extra = dh(state, prev, current)
                    if _extra:
                        extra = _extra
                    if current is None:
                        break

                if current is None:
                    extra = None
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

                # Geometry-based newline logic: new line when Y position changes significantly
                if prev:
                    y_changed = not same_y_line(prev, current, tol=2)
                    type_changed = prev.control_type != current.control_type

                    if y_changed or type_changed:
                        # Always add newline on geometry change
                        state.elems.append(f"\n{state.indent}")
                elif first_node and current.depth > 0:
                    # First child of root - add newline
                    state.elems.append(f"\n{state.indent}")

                prev = current
                prev_y = leaf_y
                first_node = False

                if current.visible:
                    state.elems.append(current.name)
                else:
                    state.elems.append(f"({current.name}) ")

                if not current.enabled and not current.visible:
                    state.elems.append("!!!")

        return "".join(state.elems)

class ChatGptRenderer(DefaultRenderer):
    display_handlers = [
        chatgpt_handler,
        chatgpt_code_handler,
        default_indent_handler
    ]

# ============================================================
# SYNTHETIC TEST CASES
# ============================================================

def test_case_1_simple_text():
    """Test simple text nodes on different lines"""
    print("=" * 60)
    print("TEST CASE 1: Simple text nodes on different Y positions")
    print("=" * 60)

    # Create a tree with text nodes at different Y positions
    root = MockUiaNode("Document", "Root", 0, rectangle=(0, 0, 800, 600))
    child1 = MockUiaNode("Text", "First line of text", 1, rectangle=(10, 10, 300, 30))
    child2 = MockUiaNode("Text", "Second line of text", 1, rectangle=(10, 40, 300, 60))
    child3 = MockUiaNode("Text", "Third line of text", 1, rectangle=(10, 70, 300, 90))
    root.children = [child1, child2, child3]

    result = ChatGptRenderer.to_text([root])
    print("OUTPUT:")
    print(repr(result))
    print("\nFORMATTED:")
    print(result)
    print()

def test_case_2_code_block():
    """Test code block handling"""
    print("=" * 60)
    print("TEST CASE 2: Code block with Edit control")
    print("=" * 60)

    root = MockUiaNode("Document", "Root", 0, rectangle=(0, 0, 800, 600))

    # Assistant message with code
    assistant_label = MockUiaNode("Text", "ChatGPT said:", 1, rectangle=(10, 10, 150, 30))
    code_label = MockUiaNode("Text", "Python", 2, rectangle=(20, 40, 100, 60))
    edit_control = MockUiaNode("Edit", "Edit code", 2, rectangle=(20, 70, 400, 200))
    # Code content would be children of Edit
    code_line1 = MockUiaNode("Text", "def hello():", 3, rectangle=(30, 80, 200, 100))
    code_line2 = MockUiaNode("Text", "    print('world')", 3, rectangle=(30, 110, 200, 130))
    code_line3 = MockUiaNode("Text", "hello()", 3, rectangle=(30, 140, 200, 160))
    edit_control.children = [code_line1, code_line2, code_line3]

    root.children = [assistant_label, code_label, edit_control]

    result = ChatGptRenderer.to_text([root])
    print("OUTPUT:")
    print(repr(result))
    print("\nFORMATTED:")
    print(result)
    print()

def test_case_3_nested_indentation():
    """Test nested elements with different depths"""
    print("=" * 60)
    print("TEST CASE 3: Nested elements with different depths")
    print("=" * 60)

    root = MockUiaNode("Document", "Root", 0, rectangle=(0, 0, 800, 600))

    # Level 1
    level1 = MockUiaNode("Group", "Level 1", 1, rectangle=(10, 10, 400, 200))
    # Level 2
    level2 = MockUiaNode("Group", "Level 2", 2, rectangle=(20, 30, 380, 180))
    # Level 3 - Text
    level3a = MockUiaNode("Text", "Deep text A", 3, rectangle=(30, 50, 200, 70))
    level3b = MockUiaNode("Text", "Deep text B", 3, rectangle=(30, 80, 200, 100))
    level2.children = [level3a, level3b]
    level1.children = [level2]
    root.children = [level1]

    result = ChatGptRenderer.to_text([root])
    print("OUTPUT:")
    print(repr(result))
    print("\nFORMATTED:")
    print(result)
    print()

def test_case_4_user_assistant_conversation():
    """Test a conversation with user and assistant messages"""
    print("=" * 60)
    print("TEST CASE 4: User/Assistant conversation")
    print("=" * 60)

    root = MockUiaNode("Document", "Root", 0, rectangle=(0, 0, 800, 600))

    # User message
    user_label = MockUiaNode("Text", "Conversation", 1, rectangle=(10, 10, 150, 30))
    user_text = MockUiaNode("Text", "Hello, how are you?", 2, rectangle=(20, 40, 300, 60))

    # Assistant message
    assistant_label = MockUiaNode("Text", "ChatGPT said:", 1, rectangle=(10, 80, 150, 100))
    assistant_text1 = MockUiaNode("Text", "I'm doing well, thank you!", 2, rectangle=(20, 110, 300, 130))
    assistant_text2 = MockUiaNode("Text", "How can I help you today?", 2, rectangle=(20, 140, 300, 160))

    root.children = [user_label, user_text, assistant_label, assistant_text1, assistant_text2]

    result = ChatGptRenderer.to_text([root])
    print("OUTPUT:")
    print(repr(result))
    print("\nFORMATTED:")
    print(result)
    print()

def test_case_5_code_with_indentation():
    """Test code block where indentation should be preserved"""
    print("=" * 60)
    print("TEST CASE 5: Code block with proper indentation")
    print("=" * 60)

    root = MockUiaNode("Document", "Root", 0, rectangle=(0, 0, 800, 600))

    # Assistant message with code
    assistant_label = MockUiaNode("Text", "ChatGPT said:", 1, rectangle=(10, 10, 150, 30))
    code_label = MockUiaNode("Text", "Python", 2, rectangle=(20, 40, 100, 60))
    edit_control = MockUiaNode("Edit", "Edit code", 2, rectangle=(20, 70, 400, 200))

    # Code lines with different indentation levels
    code_line1 = MockUiaNode("Text", "def factorial(n):", 3, rectangle=(30, 80, 300, 100))
    code_line2 = MockUiaNode("Text", "    if n <= 1:", 3, rectangle=(30, 110, 300, 130))
    code_line3 = MockUiaNode("Text", "        return 1", 3, rectangle=(30, 140, 300, 160))
    code_line4 = MockUiaNode("Text", "    return n * factorial(n-1)", 3, rectangle=(30, 170, 300, 190))
    code_line5 = MockUiaNode("Text", "print(factorial(5))", 3, rectangle=(30, 200, 300, 220))

    edit_control.children = [code_line1, code_line2, code_line3, code_line4, code_line5]
    root.children = [assistant_label, code_label, edit_control]

    result = ChatGptRenderer.to_text([root])
    print("OUTPUT:")
    print(repr(result))
    print("\nFORMATTED:")
    print(result)
    print()

if __name__ == "__main__":
    test_case_1_simple_text()
    test_case_2_code_block()
    test_case_3_nested_indentation()
    test_case_4_user_assistant_conversation()
    test_case_5_code_with_indentation()