#automatically type into browser window
from time import sleep
import sys
from pathlib import Path
import html
import keyboard

src = Path.cwd().resolve()
if src not in sys.path:
    sys.path.append(str(src))

from pywinauto.application import Application
import pywinauto.mouse as mouse
from pywinauto.controls.uiawrapper import UIAWrapper
from lib.browser_util import (
    get_active_window, get_active_browser_documents, find_windows,
    find_browser, get_window_documents, write_to_windows
    )

test_str = (
    "Things, also stuff."
    )

print("Ready?")
sleep(2)
write_to_window(test_str)
