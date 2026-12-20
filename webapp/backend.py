from __future__ import annotations
import shutil
from typing import List, Optional
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pathlib import Path
import threading
from contextlib import asynccontextmanager

import os
import sys
import datetime
import json
import time

# Append parent directory to system path
parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(parent_dir)

from lib import ROOT_DIR
from lib.conversation_block import Conversation, ConversationBlock
from lib.browser_util import (
    get_active_browser_content,
    get_browser_content,
    split_app_content,
    get_active_window,
    list_browsers, find_browser,
    find_windows,
    find_in_documents,
    click_in_window,
    write_to_window, type_to_chat,
    get_window_as_markdown,
    activate_window,
    find_window_with_title
    )
from lib.custom_logger import get_custom_logger, change_log_file
from lib.observer import SiteObserver, create_observer
from webapp.backend_utils import map_config, parse_value, yaml_to_dict, dict_to_yaml

logger = get_custom_logger(__file__, "app", add_date=False, console=True)

content_logger = get_custom_logger("content", "ContentLogger", save_to_file=True, console=False)

WEBAPP_PATH = os.path.join(parent_dir, "webapp")
CONFIG_YAML = Path(WEBAPP_PATH) / "config.yaml"
DEBUG = True

@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- startup ---
    logger.info(list(list_browsers()))
    global APP_CONFIG
    APP_CONFIG = get_config()

    # Optionally eager-init the observer here so heartbeat never has to:
    get_site_observer()
    yield
    # --- shutdown ---
    global _site_observer
    if _site_observer is not None:
        logger.info("Stopping SiteObserver polling...")
        _site_observer.stop_polling(timeout=5.0)
        logger.info("SiteObserver stopped")

app = FastAPI(debug=DEBUG, lifespan=lifespan)


origins = [
    "http://localhost:3000",
    "localhost:3000",
    "http://localhost:8000",
    "localhost:8000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class Message(BaseModel):
    content: str
    header: str
    footer: str
    role: str


class ConversationBlockModel(BaseModel):
    name: str
    text: str


class Content(BaseModel):
    content: str
    area: str

class AppConfig():
    def __init__(self, cfg_dict = None):
        if cfg_dict:
            self._dict = cfg_dict

    def dict(self):
        return {k:v for k,v in self._dict.items() if not k.startswith("_")}

    def json(self):
        _dict_repr = self.dict()
        parsed_dict_repr = {k: parse_value(v) for k, v in _dict_repr.items()}
        logger.debug("AppConfig.json %s", parsed_dict_repr)
        assert isinstance(parsed_dict_repr.get("last_update", ""), str)
        return json.dumps(parsed_dict_repr)

# ---

def get_config(old_cfg=None):
    if old_cfg:
        now = datetime.datetime.now()
        prev = old_cfg.get("last_update", datetime.datetime.now())
        if (now - prev) < datetime.timedelta(seconds=1):
            return old_cfg
    with open(CONFIG_YAML) as file:
        APP_CONFIG = map_config(file.read())
        APP_CONFIG["last_update"] = datetime.datetime.now()
        return APP_CONFIG



# logger.debug(APP_CONFIG)


@app.get("/")
async def root():

    return FileResponse(os.path.join(WEBAPP_PATH, "index.html"))


@app.get("/{file}")
async def get_specific_file(file: str):
    logger.info("getting file %s", file)
    if file in ["index.html", "script.js", "style.css"]:
        file_path = os.path.join(WEBAPP_PATH, file)
        try:
            return FileResponse(file_path)
        except FileNotFoundError:
            logger.error(f"File not found: file")
            return HTMLResponse(content="<h1>File not found</h1>", status_code=404)

@app.post("/api/v1/extra/get_json/")
async def get_json_(content:Content):
    yamlstr = content.content
    return JSONResponse(content=yaml_to_dict(yamlstr))


@app.post("/api/v1/update_textarea_content/")
async def update_textarea_content(content: Content):
    logger.debug(f"update: {content}")
    if content.area in APP_CONFIG.get("textareas", {}).keys():
        textareas = APP_CONFIG["textareas"]
        target = textareas[content.area].get("file", "")
        if not target:
            return Response("No target")
        path = Path(ROOT_DIR) / target
        shutil.move(path, str(path.with_name(path.name + ".bak")))
        with open(path, "w", encoding="UTF-8") as file:
            file.write(content.content)
    return Response("")

@app.get("/api/v1/load_config/")
async def load_config():
    global APP_CONFIG

    logger.debug(APP_CONFIG)
    cfg = AppConfig(APP_CONFIG).dict()
    logger.debug(cfg)
    if cfg.get("last_update"):
        cfg["last_update"] = cfg["last_update"].isoformat()
    for name, scr in cfg.get("userscripts", {}).items():
        path = Path(scr).resolve()
        if path.is_file():
            cfg["userscripts"][name] = {
                "path": scr,
                "source": path.read_text(encoding="utf-8")
            }

    return JSONResponse(cfg)

@app.post("/api/v1/update_config/")
async def update_config(content: Content):
    global APP_CONFIG
    logger.debug(f"update: {content}")
    prev_update = APP_CONFIG.get("last_update")
    if content.area == "textarea_config":
        _cfg = map_config(content.content)
        textareas = _cfg.get("textareas", {})

        APP_CONFIG.update(_cfg) # Full update.

        for k, v in textareas.items():
            if k in APP_CONFIG.get("textareas", {}):
                APP_CONFIG["textareas"][k].update(v)
        APP_CONFIG["last_update"] = datetime.datetime.now()



        # Commented out autosave because explicit save button exists.

        # if prev_update and APP_CONFIG["last_update"] - prev_update > 10:
        #     with open(CONFIG_YAML, "w", encoding="utf-8") as f:
        #         f.write(dict_to_yaml(APP_CONFIG))

        logger.info(APP_CONFIG)
    return


@app.get("/api/v1/get_textarea_content/{area}/")
async def get_textarea_content(area: str):
    global APP_CONFIG
    logger.debug(f"get_textarea_content {area}")
    if not area in APP_CONFIG.get("textareas", {}).keys():
        return Response(content="", media_type="text/plain")
    try:
        config = get_config(APP_CONFIG)
        textareas = config.get("textareas", {})
        target = textareas[area].get("file", "")
        if not target:
            return Response("")
        path = os.path.join(ROOT_DIR, target)

        with open(path, "r", encoding="UTF-8") as file:
            contents = file.read()
            # logger.debug(contents)
        if area == "textarea_config":
            APP_CONFIG = map_config(contents)
            logger.info(APP_CONFIG)

        return Response(content=contents, media_type="text/plain")
    except Exception as ex:
        logger.error(ex)
        raise


# @app.get("/api/v1/get_browser_content/")
# async def _get_browser_content() -> List[ConversationBlockModel]:
#     browser = find_browser("thorium")
#     content = ""
#     if browser:
#         content = get_browser_content(browser)
#     blocks = split_app_content(content, app="chatgpt")
#     conversation = Conversation()
#     for name, text, index in blocks:
#         conversation.append(ConversationBlock(name, text, index))
#     logger.debug((name, text, index))
#     # Convert ConversationBlock objects to ConversationBlockModel
#     return [
#         ConversationBlockModel(name=block.name, text=block.text) for block in conversation.blocks
#     ]

content_list = []

my_windows = {}

# Global SiteObserver instance (initialized lazily)
_site_observer: Optional[SiteObserver] = None

_observer_lock = threading.Lock()

def get_site_observer() -> SiteObserver:
    renderers = ["chatgpt", "gemini", "claude", "deepseek", "default"]
    global _site_observer
    if _site_observer is None:
        with _observer_lock:
            if _site_observer is None:   # double-checked
                browser = find_browser("thorium")
                title = browser.title.lower() if browser else ""

                renderer = next(
                    (k for k in renderers if k in title),
                    "default"
                )
                logger.info(f"Using renderer {renderer}")

                # Use thorium browser and auto-detect site (chatgpt, gemini, claude, etc.)
                _site_observer = create_observer("thorium", site=renderer, max_history=10)
                # Start background polling at 2 second intervals
                _site_observer.start_polling(interval=2.0, daemon=True)
                logger.info("SiteObserver initialized and polling started")
    return _site_observer


@app.get("/api/v1/heartbeat/")
def heartbeat():
    observer = get_site_observer()
    latest_capture = observer.latest()

    if latest_capture:
        logger.debug(f"Latest: {latest_capture.timestamp}")
    else:
        logger.debug("No capture")
    global APP_CONFIG

    if latest_capture:
        APP_CONFIG["site_visible"] = True
        content = latest_capture.raw_text
        if content:
            change_log_file(content_logger, observer._browser_handle.title)
            # Clip to sensible max:
            content = content[-8000:]
            guard = APP_CONFIG.get("messageguards", {}).get("prefix")
            if guard:
                find_guard = content.rfind(guard)
            else:
                find_guard = -1


            if find_guard == -1:
                find_guard = 0

            content = content[find_guard:]
        if not content:
            return Response()

        if (not content_list) or content != content_list[-1]:
            logger.debug("New content")
            c = latest_capture
            if c:
                content_list.append(content)
                if len(content_list) > 50:
                    del content_list[0]

                content_logger.info(c.raw_text)
            return JSONResponse({"logview": content})
    else:
        APP_CONFIG["site_visible"] = False

    return Response()

import keyboard
@app.post("/api/v1/message/")
async def post_message(message: Message):
    import time
    global APP_CONFIG
    print(message.content)
    #ChatGPT friendly settings
    post = "\n".join((message.header, message.content, message.footer))
    logger.info(post) # Don't need that twice...

    window = find_browser("thorium")
    returnfn = write_to_window(post, window, enter="shift+enter", send=True)

    keyboard.press_and_release("shift+tab")
    time.sleep(0.1)
    keyboard.press_and_release("shift+tab")
    time.sleep(0.1)
    keyboard.press_and_release("pagedown")
    keyboard.press_and_release("pagedown")
    # type_to_chat(message.content, enter="shift+enter", send=False)
    # type_to_chat(message.footer)
    returnfn("Type your message...", method="tab")
    import time
    time.sleep(0.1) # magic...

    click_in_window("Type your message...", "Edit") # To move the mouse

    return {"message": message.content}


if __name__ == "__main__":
    import uvicorn

    # uvicorn.run(app, host="0.0.0.0", port=8000)
