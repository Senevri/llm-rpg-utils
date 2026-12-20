from time import sleep
import sys
from pathlib import Path
import html

src = Path.cwd().resolve()
if src not in sys.path:
    sys.path.append(str(src))

from lib.browser_util import (
    get_active_browser_content,
    is_browser_window,
    get_active_window,
    get_active_browser_documents,
    get_window_as_markdown
    )
from html_to_markdown import convert

print("Ready!")
sleep(2)
active_window = get_active_window()
print(f"is browser:,{is_browser_window(active_window)}")
#content = get_active_browser_content()

import inspect
from pprint import pprint
docs = get_active_browser_documents()
for doc in docs:
    for d in doc.descendants():
        if d.parent():
            p_inf = d.parent().element_info
        d_inf = d.element_info
        pprint((p_inf.name, p_inf.control_type, d_inf.name, d_inf.control_type))
import html
# print(get_window_as_markdown(active_window))

#hacktime