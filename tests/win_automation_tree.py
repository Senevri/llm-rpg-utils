import sys
from pathlib import Path
from pprint import pprint
SOURCE_PATH = Path(__file__).resolve().parent.parent
if SOURCE_PATH not in map(Path, sys.path):
    sys.path.append(str(SOURCE_PATH))

from lib import windows_automation as wa
from lib import browser_util as bu
from lib.site_renderers import DefaultRenderer, ChatGptRenderer, chatgpt_handler, gemini_handler

h_wind = bu.find_browser("thorium")
docs = bu.get_window_documents(h_wind)
# print(docs)
# tree = [wa.UiaTree.build(d) for d in docs]

# #print(tree.__dict__)

def debug_renderer(c, p, l):
    return l, l.control_type

renderer = DefaultRenderer
renderer.display_handlers.append(gemini_handler)
renderer.display_handlers.append(debug_renderer)

#renderer = DefaultRenderer
#renderer.display_handler = chatgpt_handler
#renderer.display_handler = debug_renderer



print(renderer.to_text(docs))

# # [leaf.to_html() for leaf in tree]

# in_list = -1
# prev_y = 0
# prev = None
# for branch in tree:
#     for leaf in branch.walk():
#         indent = "  "*leaf.depth
#         if not prev: prev = leaf
#         leaf_y = leaf.rectangle[1]
#         if  leaf.control_type == "List":
#             print(f"\n{indent}", end="")
#             in_list = leaf.depth + 1
#         elif in_list > 0 and leaf.depth < in_list:
#             in_list = -1
#         if  (
#                 prev.control_type != leaf.control_type
#                 or leaf_y != prev_y
#             ):
#             if leaf.control_type != "Text":
#                 print(f"\n{indent}", end="")
#             if (
#                 leaf.control_type=="Text"
#                 and prev.control_type =="Text"
#                 and in_list == -1
#                 ):
#                 print(f"\n{indent}", end="")

#         prev = leaf
#         prev_y = leaf_y
#         if leaf.visible:
#             #print(leaf.name, end=f"<<{leaf.enabled}|{leaf.depth}<")
#             #print(leaf.name, end= f"{in_list}")
#             #print(leaf.name, end="|>")
#             print(leaf.name, end="")
#         else:
#             print(f"({leaf.name})", end=" ")
#         if not leaf.enabled:
#             print(leaf.name, end="!!!")
        #print(leaf.control_type, end="<")

#md = bu.convert_to_md(html)
#print(md.content)
