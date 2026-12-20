from  windows_automation import UiaNode, UiaTree
from site_renderers import (
    _RenderState, DefaultRenderer,
    simpleButtonHandler, chatgpt_code_handler,
    default_indent_handler,    remove_empty_lines_in_list,)


# DeepSeek-specific constants
DEEPSEEK_CHROME_BUTTONS = {
    "DeepThink",
    "Search",
    "Read aloud",
    "Message DeepSeek",
    "AI-generated, for reference only",
}

DEEPSEEK_CHROME_TEXTS = {
    "AI-generated, for reference only",
}

# Sidebar detection - sidebar is on the left (x < 1100)
SIDEBAR_X_THRESHOLD = 1100

# Virtualized DOM nodes report these degenerate rects; they are chrome.
_ALL_ZERO_RECTS = {(0, 0, 0, 0), (0, 0, 0, 1), (0, 0, 1, 0)}
_TEXT_NODES = {"Text", "Edit"}


def deepseek_chrome_filter(state: _RenderState, prev, leaf):
    """Filter DeepSeek chrome. Document rect = the only hard role cue."""
    if leaf is None:
        return None, None
    name_clean = leaf.name.strip()

    # HOW TO ERASE STRUCTURAL INFORMATION 101:

    if leaf.control_type in ("MenuItem", "StatusBar", "Separator", "ToolBar"):
        # WHY ARE YOU DUMB
        state.elems.append("---!!!---")
        return leaf, None

    #if leaf.control_type == "Button" and name_clean in DEEPSEEK_CHROME_BUTTONS:
    #    return None, None
    #if name_clean in DEEPSEEK_CHROME_TEXTS:
    #    return None, None
    # Root Document rect = chat frame. Not at tree[0]: its parent is an
    # app-wrapper Group off-screen from the UIA root.
    if leaf.control_type == "Document":
        state.win = leaf.rectangle
        return None, None
    # Zero rects = virtualized scrolled-away bubbles (they live in the
    # user-msg cache instead). Keep them for the match pass.
    if not leaf.visible or leaf.rectangle in _ALL_ZERO_RECTS:
        return None, None
    # Soft filter: STRICTLY outside measured window. Note: cache subtrees
    # sit inside Document rect -> safe here. Nothing else hard-excludes.
    if state.win and state.win[2] and (
            leaf.rectangle[0] < state.win[0] - 2 or leaf.rectangle[2] > state.win[2] + 2):
        return None, None
    if leaf.control_type == "Button" and not name_clean:
        return None, None

    # Filter empty Image elements
    if leaf.control_type == "Image" and not name_clean:
        return None, None
    return leaf, None

def _ds_texts(node):
    stack = [node]
    while stack:
        n = stack.pop()
        if n.control_type == "Text":
            yield n
        stack.extend(n.children)


def _ds_roles_handler(state: _RenderState, prev: Optional[UiaNode], leaf: Optional[UiaNode]) -> HandlerResult:
    """Handle OOC/IC role markers with improved formatting."""
    if leaf is None:
        return None, None

    name_clean = leaf.name.strip()

    # Detect role markers at start of text
    if name_clean.startswith("OOC:"):
        content = name_clean[4:].strip()
        if content:
            state.elems.append(f"\n**OOC:** {content}\n")
        else:
            state.elems.append("\n**OOC:**\n")
        return None, None
    if name_clean.startswith("IC:"):
        content = name_clean[3:].strip()
        if content:
            state.elems.append(f"\n**IC:** {content}\n")
        else:
            state.elems.append("\n**IC:**\n")
        return None, None

    # Detect standalone OOC/IC markers
    if name_clean == "OOC:":
        state.elems.append("\n**OOC:**\n")
        return None, None
    if name_clean == "IC:":
        state.elems.append("\n**IC:**\n")
        return None, None

    # NO YOU DINGUS IC AND OOC ARE NOT GUARANTEED TO APPEAR AND DO NOT CORRELATE IN ANY WAY WITH ASSISTANT OR USER
    # # Detect role markers from previous node
    # if prev and prev.name.strip() == "OOC:" and leaf.control_type == "Text":
    #     state.elems.append(f"\n**User:** {name_clean}\n")
    #     return None, None
    # if prev and prev.name.strip() == "IC:" and leaf.control_type == "Text":
    #     state.elems.append(f"\n**Assistant:** {name_clean}\n")
    #     return None, None

    return leaf, None

def deepseek_handler(state: _RenderState, prev: Optional[UiaNode], leaf: Optional[UiaNode]) -> HandlerResult:
    """Handle DeepSeek conversation structure."""
    if leaf is None:
        return None, None
    # First check for role markers
    role_result = _ds_roles_handler(state, prev, leaf)
    if role_result[0] is None:
        return role_result

     # Stop processing if we hit the cached tail
    assert leaf.rectangle
    if state.ds_cache_candidates and leaf.rectangle[0] >= state.ds_cache_candidates[-1].rectangle[0]:
        # If "Message Deepseek" is visible, prefer that
        if any("Message Deepseek" in t.name for t in _ds_texts(leaf)):
            pass
        else:
            return None, None

    # IT IS NOT THAT HARD DID  NOBODY READ DEFAULTRENDERER.TO_TEXT?
    if "AI-generated, for reference only"  in leaf.name:
        state.end = True
        return None, None

    # Document-direct-child Groups: rect hugs the right edge but text
    # starts ~200px inside -> candidate user-message cache subtree.
    if (state.win and leaf.control_type == "Group"
            and leaf.parent is not None
            and leaf.parent.control_type == "Document"
            and leaf.rectangle[2] >= state.win[2] - 2
            and leaf.rectangle[2] - leaf.rectangle[0] >= 300):
        L = leaf.rectangle[0]

        if any(abs(t.rectangle[0] - L) < 16 or abs(t.rectangle[2] - L) < 16
               for t in _ds_texts(leaf) if isinstance(t, UiaNode)):
            state.ds_cache_candidates.append(leaf)
        out = None if leaf.control_type == "Group" else leaf
        return  out, None

    return leaf, None



# def _deepseek_old_handler(state: _RenderState, prev, leaf):
#     """Baseline per-leaf handling (chrome/cleanup paths)."""
    # if leaf is None:
    #     return None, None

    # name_clean = leaf.name.strip()

#     # Detect "Thought for X seconds" - this is the assistant's thinking
#     if "Thought for" in name_clean and "seconds" in name_clean:
#         state.elems.append(f"\n[Thinking: {name_clean}]\n")
#         return None, None

#     # Detect OOC/IC markers at start of text
#     if name_clean.startswith("OOC:"):
#         # Extract content after "OOC:"
#         content = name_clean[4:].strip()
#         if content:
#             state.elems.append(f"\n[User] {content}\n")
#         else:
#             state.elems.append(f"\n[OOC]\n")
#         return None, None
#     if name_clean.startswith("IC:"):
#         # Extract content after "IC:"
#         content = name_clean[3:].strip()
#         if content:
#             state.elems.append(f"\n[Assistant] {content}\n")
#         else:
#             state.elems.append(f"\n[IC]\n")
#         return None, None

#     # Detect standalone OOC/IC markers
#     if name_clean == "OOC:":
#         state.elems.append(f"\n[OOC]\n")
#         return None, None
#     if name_clean == "IC:":
#         state.elems.append(f"\n[IC]\n")
#         return None, None

#     # Detect role markers - "OOC:" followed by user text, or "IC:" followed by assistant text
#     # The pattern seems to be: OOC/IC markers appear as Text nodes
#     if prev and prev.name.strip() == "OOC:" and leaf.control_type == "Text":
#         state.elems.append(f"\n[User] {name_clean}\n")
#         return None, None
#     if prev and prev.name.strip() == "IC:" and leaf.control_type == "Text":
#         state.elems.append(f"\n[Assistant] {name_clean}\n")
#         return None, None

#     # List > ListItem > [Text "• ", inline spans...].
#     # Emit "- " marker, then glue item spans to it: while li_depth
#     # is set, the base loop must not inject geometry newlines
#     # (deepseek captures have zeroed rects everywhere).
#     if leaf.control_type == "ListItem":
#         state.elems.append("\n- ")
#         state.li_depth = leaf.depth
#         return None, None
#     if state.li_depth >= 0:
#         if leaf.control_type == "Text":
#             if leaf.depth > state.li_depth:
#                 state.elems.append(leaf.name)
#             else:
#                 state.li_depth = -1
#                 state.elems.append("\n")
#                 return leaf, None
#             return None, None
#         state.li_depth = -1
#     if leaf.control_type == "Table":
#         state.elems.append("\n")
#         return None, None
#     if leaf.control_type == "Header":
#         state.elems.append(f"| {name_clean} ")
#         return None, None
#     if leaf.control_type == "DataItem":
#         state.elems.append(f"| {name_clean} ")
#         return None, None
#         state.elems.append("\n")
#         return None, None
#     if leaf.control_type == "Header":
#         state.elems.append(f"| {name_clean} ")
#         return None, None
#     if leaf.control_type == "DataItem":
#         state.elems.append(f"| {name_clean} ")
#         return None, None
#     if leaf.control_type == "Custom":
#         # Table row container - add newline after
#         state.elems.append("\n")
#         return None, None

#     # Filter out Text children of DataItem/Header (they're duplicates)
#     if leaf.control_type == "Text" and prev and prev.control_type in ("DataItem", "Header"):
#         return None, None

#     # Filter out duplicate DataItems (same name as previous)
#     if leaf.control_type == "DataItem" and prev and prev.control_type == "DataItem" and prev.name.strip() == name_clean:
#         return None, None

#     # Filter out duplicate Headers (same name as previous)
#     if leaf.control_type == "Header" and prev and prev.control_type == "Header" and prev.name.strip() == name_clean:
#         return None, None

#     # Filter out DataItems that are just "— 2/4" (continuation of previous cell)
#     if leaf.control_type == "DataItem" and name_clean.startswith("—"):
#         return None, None

#     # Filter out Text nodes that are just "— 2/4" (continuation of previous cell)
#     if leaf.control_type == "Text" and name_clean.startswith("—"):
#         return None, None

#     # Handle code blocks - look for Edit controls with code content
#     if leaf.control_type == "Edit" and leaf.name.strip():
#         # Check if this looks like code
#         if "\n" in leaf.name or leaf.name.strip().startswith("```"):
#             state.elems.append(f"\n```\n{leaf.name}\n```\n")
#             return None, None

#     return leaf, None


def deepseek_text_cleanup(text: str) -> str:
    """Post-process text to clean up DeepSeek-specific formatting."""
    import re

    # FUCK WHY NOTHING ELSE WORKS YOU REMOVED THE MARKERS DIDNT YOU
    breaks = [
        "AI-generated, for reference only",
        "Message Deepseek",
        "Read aloud"
    ]

    for b in breaks:
        idx = text.rfind(b, 1)
        if idx>0:
            text = text[:idx]

    #Fallback
    idx = text.rfind("AI-generated, for reference only", 1)
    if idx>0:
        text = text[:idx]


    # Fix multiple newlines
    text = re.sub(r'\n{3,}', '\n\n', text)

    # Clean up any remaining chrome
    lines = text.split('\n')
    cleaned = []
    for line in lines:
        stripped = line.strip()
        if stripped in DEEPSEEK_CHROME_TEXTS:
            continue
        if stripped in DEEPSEEK_CHROME_BUTTONS:
            continue
        cleaned.append(line)

    return '\n'.join(cleaned)


class DeepSeekRenderer(DefaultRenderer):
    """Renderer for DeepSeek web UI conversation trees."""
    display_handlers = [
        #deepseek_chrome_filter, #  IDIOT
        deepseek_handler,
        simpleButtonHandler,
        chatgpt_code_handler,
        default_indent_handler,

    ]
    text_parsers = [
        deepseek_text_cleanup,
        remove_empty_lines_in_list,
    ]