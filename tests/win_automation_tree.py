import sys
from pathlib import Path
from pprint import pprint
SOURCE_PATH = Path(__file__).resolve().parent.parent
if SOURCE_PATH not in map(Path, sys.path):
    sys.path.append(str(SOURCE_PATH))

from lib import windows_automation as wa
from lib import browser_util as bu
from lib.site_renderers import (
    DefaultRenderer, ChatGptRenderer, GeminiRenderer, DeepSeekRendererV2,
    chatgpt_handler, gemini_handler, chatgpt_code_handler
    )

from lib.claude_renderer import ClaudeRenderer

h_wind = bu.find_browser("thorium")
docs = bu.get_window_documents(h_wind)
# print(docs)
tree = [wa.UiaTree.build(d, include_invisible=True, capture_text_attributes=True) for d in docs]

# #print(tree.__dict__)

def debug_renderer(c, p, l):
    #print((">>>>>>", l.name))
    return l, f"{l.control_type}!{l.depth}!{l.rectangle[0], l.rectangle[3]}="

#
#renderer = DefaultRenderer

#renderer = GeminiRenderer

#renderer = ChatGptRenderer
#renderer = ClaudeRenderer
renderer=DeepSeekRendererV2
#renderer.display_handlers.append(chatgpt_code_handler)
#renderer.display_handlers.insert(0, debug_renderer)
print(renderer.to_text(docs))
#[print(t.to_json()) for t in tree ]
