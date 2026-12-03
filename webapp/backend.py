import shutil
from typing import List, Optional
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

import os
import sys
import datetime
import json

# Append parent directory to system path
parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(parent_dir)

from lib import ROOT_DIR
from lib.conversation_block import Conversation, ConversationBlock
from lib.browser_util import (
    get_active_browser_content,
    split_app_content,
    get_active_window,
    list_browsers, find_browser,
    find_window,
    write_to_window, type_to_chat)
from lib.custom_logger import get_custom_logger
from webapp.backend_utils import map_config, parse_value

logger = get_custom_logger(__file__, "app", add_date=False, console=True)

WEBAPP_PATH = os.path.join(parent_dir, "webapp")
DEBUG = True

app = FastAPI(debug=DEBUG)
logger.info(list(list_browsers()))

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
        self.labels = {}
        self.files  = {}
        self.styles = {}
        if cfg_dict:
            self.from_dict(cfg_dict)

    def from_dict(self, cfg_dict:dict):
        logger.debug("cfg_dict, %s", cfg_dict)
        for k, v in cfg_dict.items():
            if k not in ["collapsed", "files"]:
                self.labels[k] = v
                continue
        self.files.update(cfg_dict.get('files', {}))
        self.styles.update(cfg_dict.get('collapsed', {}))
        logger.debug("AppConfig.from_dict: %s", self)
        return self

    def dict(self):
        return {k:v for k,v in self.__dict__.items() if not k.startswith("_")}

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
    with open("config.txt") as file:
        APP_CONFIG = map_config(file.read())
        APP_CONFIG["last_update"] = datetime.datetime.now()
        return APP_CONFIG


APP_CONFIG = get_config()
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


@app.post("/api/v1/update_textarea_content/")
async def update_textarea_content(content: Content):
    logger.debug(f"update: {content}")
    if content.area in APP_CONFIG.get("files", {}).keys():
        path = os.path.join(ROOT_DIR, APP_CONFIG["files"][content.area])
        shutil.move(path, path + ".bak")
        with open(path, "w", encoding="UTF-8") as file:
            file.write(content.content)
    return

@app.get("/api/v1/load_config/")
async def load_config():
    global APP_CONFIG

    logger.debug(APP_CONFIG)
    cfg = AppConfig(APP_CONFIG).json()
    logger.debug(cfg)
    return JSONResponse(cfg)

@app.post("/api/v1/update_config/")
async def update_config(content: Content):
    global APP_CONFIG
    logger.debug(f"update: {content}")
    if content.area == "textarea_config":
        _cfg = map_config(content.content)
        for k, v in _cfg.get("files", {}).items():
            if os.path.exists(os.path.join(ROOT_DIR, v)):
                APP_CONFIG["files"][k] = v
        APP_CONFIG["last_update"] = datetime.datetime.now()

        logger.info(APP_CONFIG)
    return


@app.get("/api/v1/get_textarea_content/{area}")
async def get_textarea_content(area: str):
    global APP_CONFIG
    logger.debug(f"get_textarea_content {area}")
    if not area in APP_CONFIG.get("files", {}).keys():
        return Response(content="", media_type="text/plain")
    try:
        config = get_config(APP_CONFIG)
        path = os.path.join(ROOT_DIR, config["files"][area])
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


@app.get("/api/v1/get_browser_content")
async def get_browser_content() -> List[ConversationBlockModel]:
    browser = find_browser("thorium")
    content = ""
    if browser:
        content = get_browser_content(browser)
    blocks = split_app_content(content, app="chatgpt")
    conversation = Conversation()
    for name, text, index in blocks:
        conversation.append(ConversationBlock(name, text, index))
    logger.debug((name, text, index))
    # Convert ConversationBlock objects to ConversationBlockModel
    return [
        ConversationBlockModel(name=block.name, text=block.text) for block in conversation.blocks
    ]


@app.post("/api/v1/message")
async def post_message(message: Message):
    print(message.content)
    #ChatGPT friendly settings
    post = "\n".join((message.header, message.content, message.footer))
    returnfn = write_to_window(post, "thorium", enter="shift+enter", send=True)
    # type_to_chat(message.content, enter="shift+enter", send=False)
    # type_to_chat(message.footer)
    returnfn()

    return {"message": message.content}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)
