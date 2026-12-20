from lib.custom_logger import get_custom_logger
from datetime import datetime
import yaml
import json

logger = get_custom_logger(
    __file__,
    __name__,
)


# def map_config(contents: str):
#     lines = contents.split("\n")
#     cfg = {}
#     for line in lines:
#         logger.debug(line)
#         components = line.split("=")
#         if len(components) == 2:
#             cfg[components[0].strip()] = components[1].strip()
#         if len(components) == 3:
#             cmd, target, file = components
#             if cmd == "setfile":
#                 if "files" not in cfg:
#                     cfg["files"] = {}
#                 cfg["files"][target.strip()] = file.strip()
#             if cmd == "collapse":
#                 cfg["collapse"] = {components[1].strip(): components[2].strip()=="true"}
#     return cfg

def yaml_to_dict(yaml_str):
    _dict = yaml.safe_load(yaml_str)
    return _dict

def map_config(contents: str):
    return yaml.safe_load(contents) or {}

def dict_to_yaml(conf_dict):
    return yaml.safe_dump(conf_dict)


def parse_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    _types = (float, int, dict, str)
    if type(value) not in _types:

        if str(value).isnumeric():
            for t2 in (float, int):
                try:
                    value = t2(value)
                    return value
                except ValueError:
                    continue
        try:
            value = dict(value)
            return value
        except TypeError:
            return str(value)

    return str(value)


import re

def safe_filename(title: str, max_length: int = 120) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title)
    title = re.sub(r"\s+", " ", title).strip(" .")
    title = title[:max_length].rstrip(" .")

    if not title:
        title = "untitled"

    # Windows reserved device names
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", title, re.I):
        title = "_" + title

    return title
