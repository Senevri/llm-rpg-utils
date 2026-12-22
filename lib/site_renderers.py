import re
import html
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple
from windows_automation import UiaNode, UiaTree
from custom_logger import get_custom_logger

from uia_tree_to_markdown_v2 import render_markdown, UiaSnapshot

import logging
logger =  get_custom_logger(__file__, __name__, level=logging.DEBUG)

# Not generic don't care
USER_TAG = "[User]:"
ASSISTANT_TAG = "[Assistant]:"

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
    para_depth: int = -1
    li_depth: int = -1  # depth of the ListItem container we're gluing inline spans for
    win = None  # root Document rect, for RELATIVE position tests only
    chat_depth: int = -1  # depth of the chat container landmark; -1 = not found
    ds_push_anchor: Optional[UiaNode] = None  # child of Document pushed to right edge
    ds_cache_candidates: List = field(default_factory=list)  # push-zone subtrees
    ds_cache_anchor: Optional[UiaNode] = None  # deduped trailing user-msg cache
    ds_blocks: List = field(default_factory=list)  # (top_y, node, role)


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

# Todo: change handler signature so it can return a list of elems/append to elems instead of namehacking?
def default_indent_handler(state, prev, leaf) -> HandlerResult:
    # List handlers do their own thing
    if prev and prev.depth > leaf.depth and state.in_list < 0:
        state.elems.append("\n")
    return leaf, None


def simpleButtonHandler(state, prev, leaf):
    if leaf.control_type=="Button":
        leaf.name = f"|{leaf.name}|"
    return leaf, None


class DefaultRenderer:
    display_handlers: List[DisplayHandler] = [default_indent_handler]
    text_parsers: List[Callable] = []
    stability_markers: List[Callable] = []

    @classmethod
    def _handlers(cls) -> List[DisplayHandler]:
        return list(cls.display_handlers)

    @classmethod
    def to_text(cls, docs: list, display: str = "CTRL") -> str:
        state = _RenderState()

        trees = [
            d if isinstance(d, UiaTree)
            else UiaTree.from_dict(d) if isinstance(d, dict)
            else UiaTree.build(d)
            for d in docs
        ]

        prev_y = 0
        prev: Optional[UiaNode] = None
        extra: Optional[str] = None
        first_node = True

        for branch in trees:
            for leaf in branch.walk():
                if state.skip_depth >= 0:
                    if leaf.depth > state.skip_depth:
                        continue
                    # we've popped back out — resume normal processing
                    state.skip_depth = -1

                state.indent = "  " * leaf.depth

                current: Optional[UiaNode] = leaf
                # if current:
                #     current.name = html.escape(current.name)

                for dh in cls._handlers():
                    if not current:
                        break
                    try:
                        current, _extra = dh(state, prev, current)
                    except Exception as ex:
                        logger.exception(ex)
                        raise ex
                    assert_out = ("ASSERT",
                        dh.__name__, type(current)
                        )
                    assert current is None or isinstance(current, UiaNode), assert_out
                    assert current is None or isinstance(current.name, str), assert_out


                    if _extra:
                        extra = _extra
                    if current is None:
                        logger.debug (("break", dh.__name__))
                        break

                if current is None:
                    extra = None
                    prev = leaf # We can use parent if we need the parent
                    continue

                #leaf = current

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


                # Geometry-based newline logic: new line when Y position changes significantly
                if prev:
                    y_changed = not same_y_line(prev, current, tol=state.line_tolerance)
                    type_changed = prev.control_type != current.control_type
                    if y_changed or type_changed:
                        # Always add newline on geometry change
                        state.elems.append(f"\n{state.indent}")

                elif first_node and current.depth > 0:
                    # First child of root - add newline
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

            if state.in_code > 0:
                state.elems.append("\n```\n")
            state.in_code = -1

        text = "".join(state.elems)


        text = "".join(state.elems)
        for parser in cls.text_parsers:
            text = parser(text)
        return text



GEMINI_CHROME_BUTTONS = {
    "hyvä vastaus",
    "huono vastaus",
    "kopioi",
    "kopioi kehote",
    "muokkaa",
    "laajenna",
    "toista",
}


# def gemini_handler(state: _RenderState, prev: Optional[UiaNode], leaf: Optional[UiaNode]) -> HandlerResult:
#     state.line_tolerance = 4
#     if leaf is None:
#         return None, None

#     name_clean = leaf.name.strip()

#     if "Gemini sanoi" in name_clean:
#         leaf.name = f"\n{ASSISTANT_TAG}\n"
#         return leaf, None

#     if leaf.control_type == "Button" and name_clean.lower() in GEMINI_CHROME_BUTTONS:
#         return None, None

#     if prev and prev.control_type == "Button" and  prev.name.lower() == "näytä lisää vaihtoehtoja":
#         if leaf.control_type == "Text":
#             state.elems.append(f"\n{USER_TAG}\n")


#     if leaf.control_type == "Button" and name_clean.lower() == "näytä lisää vaihtoehtoja":
#         state.elems.append("\n---\n")
#         return None, None

#     if leaf.control_type in ("MenuItem", "StatusBar"):
#         return None, None

#     if leaf.control_type == "Text":
#         if leaf.rectangle and leaf.rectangle[3] == 0:
#             #state.elems.append("\n<intentionalnewline>\n")
#             state.elems.append("\n\n")

#     # Don't add newlines here - main loop handles geometry-based newlines
#     return leaf, None

def gemini_handler(state: _RenderState, prev: Optional[UiaNode], leaf: Optional[UiaNode]) -> HandlerResult:
    if leaf is None:
        return None, None

    name_clean = leaf.name.strip()

    if "Gemini sanoi" in name_clean:
        state.para_depth = -1
        state.li_depth = -1
        leaf.name = f"\n{ASSISTANT_TAG}\n"
        return leaf, None

    # Markdown list source: <ul><li> -> List > ListItem > [inline Text spans].
    # Glue the spans of one item into a single "- item" line.
    if leaf.control_type == "ListItem":
        state.para_depth = -1
        state.li_depth = leaf.depth
        state.elems.append(f"\n- ")
        return None, None
    if state.li_depth >= 0:
        if leaf.depth > state.li_depth:
            # inline span inside the current item
            state.elems.append(leaf.name)
            return None, None
        state.li_depth = -1  # popped out of the item

    if leaf.control_type == "Button" and name_clean.lower() in GEMINI_CHROME_BUTTONS:
        return None, None

    if prev and prev.control_type == "Button" and prev.name.lower() == "näytä lisää vaihtoehtoja":
        if leaf.control_type == "Text":
            state.elems.append(f"\n{USER_TAG}\n")

    if leaf.control_type == "Button" and name_clean.lower() == "näytä lisää vaihtoehtoja":
        state.para_depth = -1
        state.elems.append("\n---\n")
        return None, None

    if leaf.control_type in ("MenuItem", "StatusBar"):
        return None, None

    # --- Paragraph / inline-span handling ---
    if leaf.control_type == "Text":
        # Case A: Empty-named Text container (<p> that has inline child spans at depth + 1)
        if leaf.name == "":
            state.para_depth = leaf.depth
            state.elems.append(f"\n\n{state.indent}")
            return None, None

        # Case B: Inside a <p> container (depth > para_depth) -> inline span, glue directly!
        if state.para_depth >= 0 and leaf.depth > state.para_depth:
            state.elems.append(leaf.name)
            return None, None

        # Case C: Popped out of a <p> container back to sibling level
        if state.para_depth >= 0 and leaf.depth <= state.para_depth:
            state.para_depth = -1

        # Case D: Standalone leaf <p> (no children, has text directly)
        if prev and prev.control_type == "Text":
            if same_y_line(prev, leaf, tol=state.line_tolerance):
                # to_text() will NOT emit \n{indent} because Y didn't change (e.g. both [0,0,0,0])
                state.elems.append(f"\n\n{state.indent}")
            else:
                # to_text() WILL emit \n{indent}, so just add 1 extra \n for the blank line
                state.elems.append("\n")
    else:
        state.para_depth = -1
        state.li_depth = -1

    return leaf, None


MD_CODES = "Python JavaScript YAML".split(" ")
MD_CODES.extend(["Plain text"])

TURN_MARKERS = {"Sinä sanoit", "ChatGPT said:", "Conversation"}  # add English variants if your UI flips language


def chatgpt_code_handler(state, prev, leaf):
    # Language label (consumed; emitted with the opening fence)
    if leaf.name in MD_CODES and state.in_code <= 0:
        state.code_str = leaf.name
        return None, None

     # Close on a turn marker or on popping out of the block
    if state.in_code > 0 and (leaf.name in TURN_MARKERS or leaf.depth < state.in_code):
        state.elems.append("\n```\n\n")
        state.in_code = -1

    # Exit code block first, so a new block can open cleanly right after
    if state.in_code > 0 and leaf.depth < state.in_code:
        state.elems.append("\n```\n\n")
        state.in_code = -1

    # Enter code block: ONLY on the Edit control, and only once
    if leaf.control_type == "Edit":
        if state.in_code > 0:
            return None, None  # already inside a block, don't re-fence
        state.in_code = max(leaf.depth, 1)
        state.elems.append(f"\n```{state.code_str}\n")
        state.code_str = ""
        return None, None

    # Code-related buttons must never open/close anything; just drop them
    if leaf.control_type == "Button" and leaf.name.strip() in ("Edit code", "Run code", "Copy code"):
        return None, None

    return leaf, None

CHATGPT_CHROME_BUTTONS = [
    "Copy message",
    "Share prompt",
    "Edit message",
    "Dismiss rating prompt",
    "Add files and more",
    "Claim offer",
    "Pin chat",
    "Unpin chat",
    "Show more",
    "Enable word wrap",
    #"Edit code"
    "Copy code",
    "Run code",
    #"Read aloud", Used in detection
    #"Copy",
    #"Share"

]

def chatgpt_button_handler(state, prev, leaf):
    default_buttons = CHATGPT_CHROME_BUTTONS

    if leaf.name.strip() in default_buttons:
        logger.debug((leaf.name, leaf.control_type))
    #     if leaf.control_type == "Button":
    #         return None, None

    if leaf.control_type == "Button":
        logger.debug(f"'{leaf.name}'")
        if leaf.name.strip() in default_buttons:
            logger.debug ("Remove")
            return None, None
    return leaf, None

def code_value_handler(state, prev, leaf):
    """Render a code Edit from its captured ValuePattern text and skip the
    flat Text-token children that would otherwise run together."""
    if leaf.control_type == "Edit" and leaf.name.strip() == "Edit code":
        code = leaf.value  # captured at snapshot time, see UiaNode.from_wrapper
        if code:
            lang = state.code_str or ""
            state.code_str = ""
            state.elems.append(f"\n```{lang}\n{code}\n```\n")
            state.in_code = -1
            state.skip_depth = leaf.depth   # ← skip the Text children
            return None, None
        # ValuePattern wasn't available — fall back to walking children
        state.in_code = leaf.depth
        state.elems.append(f"\n```{state.code_str}\n")
        state.code_str = ""
        return None, None

    # close the code block if we walked children (fallback path)
    if state.in_code > 0 and leaf.depth < state.in_code:
        state.elems.append("\n```\n\n")
        state.in_code = -1
    return leaf, None

def chatgpt_handler(state: _RenderState, prev: Optional[UiaNode], leaf: Optional[UiaNode]) -> HandlerResult:
    state.line_tolerance = 3 # sets multiple times, oh well.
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

    if leaf.control_type == "Hyperlink":
        state.in_ad = True
        state.elems.append(f" [{leaf.name}] ") # Put the first value there just in case
        # TODO: newline not ideal but it's a pain...

    if state.in_ad:
        if leaf.name == "Ad options" or leaf.control_type in ("Text", "Statusbar"):
            state.in_ad = False
        else:
            return None, None

    if leaf.name == "Ad options":
        leaf.name = "\n---<ad>---\n"
    if leaf.control_type == "Separator":
        state.elems.append("\n\n---\n\n")
        #state.elems.append(USER_TAG + "\n")
        return None, None

    if leaf.name == "ChatGPT said:":
        leaf.name = f"\n{ASSISTANT_TAG}\n"
        state.role = "Assistant"
        return leaf, None
    if prev:
        # logger.debug(prev)
        pass
    if (leaf.name == "Sinä sanoit"
        or (state.role=="Assistant" and leaf.name.startswith("\n      \n\n\n"))
        # or (prev and prev.control_type=="Button"
        # and prev.depth==3
        # and leaf.control_type == "Text"
        # and leaf.depth==3)
        or (isinstance(prev, UiaNode) and prev.name.strip() == "Conversation<")):
        state.elems.append(f"\n{USER_TAG}\n")
        state.role = "User"
        return leaf, None
    if leaf.name.strip() == "Conversation":
        state.elems.append(f"\n{USER_TAG}\n")
        state.role = "User"
        return None, None
    if leaf.control_type in ("MenuItem", "Image"):
        return None, None
    #if leaf.control_type == "Button":
        #leaf.name = ""

    # Don't add newlines here - main loop handles geometry-based newlines
    return leaf, None


def gemini_text_cleanup(text:str):
    logger.warn("hello!")
    removables = [
        "|Hyvä vastaus||Huono vastaus|",
        "|Toista|",
        "|Jaa ja vie||Kopioi|",
        "|Näytä lisää vaihtoehtoja|"
    ]
    for r in removables:
        text = text.replace(r, "")



    out = []
    for line in text.split("\n"):
        line = line.rstrip()
        if line.startswith(("IC:", "OOC:")):
            out.append("\n")
        # if "<intentionalnewline>" in line: # HACK!!!
        #     out.append("\n")
        #     continue
        out.append(line)

    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


def _starts_with_numbered_list(linestr):
    idx = linestr.find(". ")
    if idx > 0 and str(linestr[:idx]).isnumeric():
        return True
    return False

def _is_list_start(linestr):
    start_tokens= ["• ", "- "]
    for ls in start_tokens:
        if linestr.startswith(ls):
            return True
    return _starts_with_numbered_list(linestr)

def _is_list_continuation(line: str, list_indent: int) -> bool:
    stripped = line.lstrip()
    if not stripped:
        return False
    indent = len(line) - len(stripped)
    # Indented text belonging to the active list item (and not a new heading/turn tag)
    return indent > list_indent and not stripped.startswith("## ")


def remove_empty_lines_in_list(text: str) -> str:
    lines = text.split("\n")
    out = []
    in_list = False
    list_indent = 0

    for line in lines:
        stripped = line.strip()

        if not stripped:
            # Drop blank lines while inside a list so items stay tight
            if in_list:
                continue
            out.append("")
            continue

        if _is_list_start(stripped):
            in_list = True
            list_indent = len(line) - len(line.lstrip(" "))
            out.append(line.rstrip())
        elif in_list and _is_list_continuation(line, list_indent):
            out.append(line.rstrip())
        else:
            # Left the list (new paragraph, heading, or unindented block)
            in_list = False
            list_indent = 0
            out.append(stripped if stripped.startswith("## ") else line.rstrip())

    return "\n".join(out)

def cut_to_last_element_from_bottom(text: str, elem: str):
    idx = text.rfind(elem)
    if idx == -1:
        return text
    return text[:idx]


def cut_wrap(text):
    return cut_to_last_element_from_bottom(text, "Kysy Geminiltä")

class GeminiRenderer(DefaultRenderer):

    display_handlers = [
        chatgpt_code_handler,
        gemini_handler,
        simpleButtonHandler,
        # default_indent_handler
        ]
    text_parsers = [
        # remove_empty_lines_in_list,
        gemini_text_cleanup,
        cut_wrap
        ]


def bugtextparser(text):
    # I HATE EVERYTHING
    def _get_indent(line):
        return len(line) - len(line.lstrip(" "))

    def _handle_section(section):
        if not section:
            return []
        indents = [_get_indent(l) for l in section if l.lstrip()]
        if not indents:
            return []
        min_indent = min(indents)
        base = 2
        out = []
        for line in section:
            stripped = line.lstrip()
            if not stripped:
                out.append("")
                continue
            rel = _get_indent(line) - min_indent
            out.append(" " * (base + rel) + stripped)
        return out

    text = text.replace("|Copy||Read aloud||Share|", f"\n{USER_TAG}\n")
    text = text.replace("|Copy||Share|", f"\n{USER_TAG}\n")
    text = text.replace("|Share|", f"\n{USER_TAG}\n")
    text = text.replace(f"{USER_TAG}\n{USER_TAG}\n", f"{USER_TAG}\n")
    text = text.replace("\n, ", ", ") # Never start a line with a newline
    text = cut_to_last_element_from_bottom(text, "|Copy|")
    out_lines = []
    in_user_lines = False
    base_indent = None
    blanks = 0
    user_section = []
    assistant_section = []

    for i, line in enumerate(text.split('\n')):
        stripped = line.lstrip()
        if not stripped:
            blanks += 1
        else: blanks = 0
        if blanks > 1: #
            continue
        if stripped.startswith(f"{USER_TAG}"):
            out_lines.extend(_handle_section(assistant_section))
            assistant_section = []
            in_user_lines = True
            user_section.append(f"## {stripped}") # Tags go to base

        elif stripped.startswith(ASSISTANT_TAG):
            out_lines.extend(_handle_section(user_section))
            user_section = []
            in_user_lines = False
            assistant_section.append(f"## {stripped}") # Tags go to base

        elif len(out_lines) > 1 and stripped.startswith(", "):
            out_lines[-1] += stripped
        else:
            if "Continued from [" in line:
                line = "  " + stripped + "\n"
            if in_user_lines:
                user_section.append(line)
            else:
                assistant_section.append(line)



    if user_section:
        out_lines.extend(_handle_section(user_section))
    if assistant_section:
        out_lines.extend(_handle_section(assistant_section))
    return "\n".join(out_lines)

def final_cleanup(text):
    removables = ["|Read aloud|", "|Copy|"]
    for r in removables:
        text = text.replace(r, "")
    return text





def zero_printer(state, prev, leaf):
    err = None
    if leaf.rectangle[3] == 0:
        err = f"!{leaf.depth}!"
    return leaf, err

def leaf_printer(state, prev, leaf):
    logger.debug(f"LEAFPR {str(leaf)}")
    return leaf, None


class ChatGptRenderer(DefaultRenderer):
    display_handlers = [
        #zero_printer,
        # leaf_printer,
        #
        chatgpt_code_handler,
#        code_value_handler,
        default_indent_handler,
        chatgpt_handler, #
        chatgpt_button_handler,
        simpleButtonHandler,


        ]
    text_parsers = [
        bugtextparser,
        remove_empty_lines_in_list,
        final_cleanup
    ]
def comma_never_starts_line(text):
    lines = text.split("\n")
    out = []

    for line in lines:
        if line.lstrip().startswith(",") and out:
            while out and not out[-1].strip():
                out.pop()
            if out:
                out[-1] += line
            else:
                out.append(line)
        else:
            out.append(line)

    return "\n".join(out)


def textbox_visible(_defaultstr):
    def wrapper(text):
        return _defaultstr in text

    return wrapper


class DeepSeekRendererV2:
    stability_markers:list =  [
        textbox_visible("Message DeepSeek")
    ]

    @classmethod
    def to_text(cls,  docs:list):
        text = ""
        # Polymorphic input: accept a pre-built UiaTree (built once by the
        # observer and reused, so we don't re-walk the live UIA), a dict /
        # JSON snapshot (offline re-render from history, no browser
        # attached), or a live pywinauto doc (original behavior). The live
        # path is the only one that needs capture_text_attributes /
        # include_invisible; snapshots already carry whatever was captured.
        trees = [
            d if isinstance(d, UiaTree)
            else UiaTree.from_dict(d) if isinstance(d, dict)
            else UiaTree.build(
                d, capture_text_attributes=True,
                include_invisible=True)
            for d in docs
        ]
        for doc in trees:
            snap = UiaSnapshot.from_json_str(doc.to_json())

            """ Viewport: all (default), virtualized, real, onscreen,
                partial, offscreen, visible (= onscreen+partial)"""
            rendered = render_markdown(
                snap,
                mode="rendered", # rendered, tree, debug
                prune_decorative=True, # images, textless buttons
                include_metadata=False,
                include_rect=False,
                show_position=False,
                max_text_len=128000,
                order="dom", # Dom, rect
                viewport_filter="all",
                coalesce_inline_runs=True
                                )
            text += rendered
            # Postprocessing

        for parser in [comma_never_starts_line]:
            text = parser(text)

        return text
