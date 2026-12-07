from typing import Optional, Callable, List
from windows_automation import UiaTree, UiaNode



class DefaultRenderer:
    display_handlers:List[Callable] = []
    state:dict = {
    }
    in_list = -1

    @classmethod
    def to_text(cls, docs:list, display="CTRL"):
        cls.elems:list = []
        tree = [UiaTree.build(d) for d in docs]

        prev_y = 0
        prev = None
        extra = None
        for branch in tree:
            for leaf in branch.walk():
                indent = "  "*leaf.depth
                cls.indent = indent
                # One solution. Could also do partials?
                for dh in cls.display_handlers:
                    leaf, _extra = dh(cls, prev, leaf)
                    extra = _extra or extra
                    if leaf is None:
                        break
                if not leaf:
                    continue
                if extra:
                    cls.elems.append(f"<{extra}>")
                if not prev: prev = leaf
                leaf_y = leaf.rectangle[3]
                if  leaf.control_type == "List":
                    cls.elems.append(f"\n{indent}")
                    cls.in_list = leaf.depth + 1
                elif cls.in_list > 0 and leaf.depth < cls.in_list:
                    cls.in_list = -1
                if  (
                        prev.control_type != leaf.control_type
                        or leaf_y != prev_y
                    ):
                    if leaf.control_type != "Text":
                        cls.elems.append(f"\n{indent}")
                prev = leaf
                prev_y = leaf_y
                if leaf.visible:
                    #print(leaf.name, end=f"<<{leaf.enabled}|{leaf.depth}<")
                    #print(leaf.name, end= f"{in_list}")
                    #print(leaf.name, end="|>")
                    cls.elems.append(leaf.name)
                else:
                    cls.elems.append(f"({leaf.name}) ")
                if not leaf.enabled:
                    cls.elems.append(leaf.name + "!!!")
        return "".join(cls.elems)

def gemini_handler(cls, prev, leaf):
    if "Gemini sanoi" in leaf.name:
        leaf.name="[Assistant]:\n"
    return leaf, None


def chatgpt_handler(cls, prev, leaf):
    indent = cls.indent
    if cls.end:
        return None, None
    # if leaf.name.find("ChatGPT can make mistakes") != -1:
    #     cls.end=True
    #     return None, None
    for _str in [
        "ChatGPT can make mistakes. Check important info.",
        "Latest response",
        "Ask ChatGPT"
        ]:
        if _str in leaf.name:
            return None, None
    if leaf.control_type == "Hyperlink":
        cls.in_ad = True
    if cls.in_ad:
        if (
            leaf.name=="Ad options"
            or leaf.control_type in ["Text", "Statusbar"]
            ):
            cls.in_ad = False

        else:
            return None, None
    if leaf.name == "Ad options":
        leaf.name="\n---\n"
    if leaf.control_type == "Separator":
        leaf.name = "\n\n---\n\n"
    if leaf.name == "ChatGPT said:":
        leaf.name = f"\n[Assistant]:\n"
        return leaf, None
    if leaf.control_type in "MenuItem Image".split(" "):
        return None, None
    if leaf.control_type == "Button":
        leaf.name=""
    if leaf.control_type == "Edit" and leaf.name.strip()=="Edit code":
        leaf.name = r"```" + f"\n{indent}"
        cls.in_code = leaf.depth
    if cls.in_code>0 and leaf.depth<cls.in_code:
        leaf.name = "  "*(cls.in_code-3) + f"```\n\n{leaf.name}"
        cls.in_code = -1
    if cls.in_code == -1 and leaf.control_type=="Edit":
        leaf.control_type="Text"
    if (
        leaf.control_type=="Text"
        and prev.control_type =="Text"
        and cls.in_list == -1
        ):
        #if abs(leaf.rectangle[3] - prev.rectangle[3]) <4:
        if leaf.rectangle[3] == prev.rectangle[3]:
            pass
        else:
            leaf.name = (f"\n{leaf.name}")

    #return leaf, f"{leaf.control_type}:{leaf.depth}|{leaf.rectangle[0]}"
    return leaf,  None # (leaf.rectangle[1], leaf.rectangle[3]) # (leaf, str(leaf.depth))

class ChatGptRenderer(DefaultRenderer):
    display_handlers = [chatgpt_handler]
    in_code = -1
    in_ad = False
    end = False
    start = False
