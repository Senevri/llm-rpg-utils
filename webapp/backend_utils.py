from lib.custom_logger import get_custom_logger
from datetime import datetime

logger = get_custom_logger(
    __file__,
    __name__,
)


def map_config(contents: str):
    lines = contents.split("\n")
    cfg = {}
    for line in lines:
        logger.debug(line)
        components = line.split("=")
        if len(components) == 2:
            cfg[components[0].strip()] = components[1].strip()
        if len(components) == 3:
            cmd, target, file = components
            if cmd == "setfile":
                if "files" not in cfg:
                    cfg["files"] = {}
                cfg["files"][target.strip()] = file.strip()
            if cmd == "collapse":
                cfg["collapsed"] = components[0].strip()
    return cfg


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
