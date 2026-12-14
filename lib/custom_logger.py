"""Some basic logging for the project"""

import logging
import sys
import traceback
from logging.handlers import RotatingFileHandler
from datetime import datetime
from pathlib import Path
import re
import threading

def safe_filename(title: str, max_length: int = 120) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title)
    title = re.sub(r"\s+", " ", title).strip(" .")
    title = title[:max_length].rstrip(" .") or "untitled"

    if re.match(
        r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)",
        title,
        re.I,
    ):
        title = "_" + title

    return title


def change_log_file(logger: logging.Logger, title: str):
    """Change the destination of an existing rotating file handler."""
    path = CONFIG.LOG_PATH / f"{safe_filename(title)}.log"
    path.parent.mkdir(parents=True, exist_ok=True)

    for handler in logger.handlers:
        if isinstance(handler, RotatingFileHandler):
            handler.acquire()
            try:
                handler.flush()
                handler.close()
                handler.baseFilename = str(path.resolve())
                handler.stream = handler._open()
            finally:
                handler.release()
            return path

    raise ValueError(f"No RotatingFileHandler found on {logger.name}")


# from lib.__initpkg__ import CONFIG


class CONFIG:
    FILE_LOG_ENABLED = True
    ADD_DATE_TO_LOG_FILE = False
    CONSOLE_LOGGING = True
    LOG_PATH = Path("logs")


def get_custom_logger(
    file,
    name,
    save_to_file=CONFIG.FILE_LOG_ENABLED,
    add_date=CONFIG.ADD_DATE_TO_LOG_FILE,
    console=CONFIG.CONSOLE_LOGGING,
    fmt=None,
    fltr=None,
    level=logging.DEBUG,
) -> logging.Logger:
    """
    Returns a logger with the specified configuration.

    Args:
        file (str): The name of the log file.
        name (str): The name of the logger.
        save_to_file (bool, optional): Whether to save logs to a file. Defaults to True.
        add_date (bool, optional): Whether to add a date to the log file name. Defaults to False.
        console (bool, optional): Whether to log to the console. Defaults to True.
        fmt (str, optional): The log message format. Defaults to None.
        fltr (logging.Filter, optional): The log filter. Defaults to None.

    Returns:
        logging.Logger: The configured logger.

    Example:
        ```python
        logger = get_custom_logger("app", "my_logger", add_date=True, console=False)
        logger.debug("Debug message")
        logger.info("Info message")
        logger.warning("Warning message")
        logger.error("Error message")
        logger.critical("Critical message")
        ```
    """
    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.warn = logger.warning
    fmt = logging.Formatter(
        fmt=fmt or "%(name)-8s :: %(asctime)s :: %(levelname)-8s :: %(message)s"
    )

    if save_to_file:
        if not CONFIG.LOG_PATH.exists():
            CONFIG.LOG_PATH.mkdir(parents=True, exist_ok=True)
        file += datetime.now().strftime("_%Y-%m-%d_%H-%M-%S") if add_date else ""
        file = Path(file).name
        fh = RotatingFileHandler(
            CONFIG.LOG_PATH / f"{file}.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=10,
            encoding="utf-8",
        )
        fh.setFormatter(fmt)
        logger.addHandler(fh)

    if console:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        if fltr:
            sh.addFilter(fltr)
        logger.addHandler(sh)

    return logger


def get_except_details():
    """
    Fetches and formats exception details into a string that can be attached to logging.
    Needs to be called from inside an exception handler.
    """
    # pylint: disable=E0633
    exc_type, exc_value, exc_traceback = sys.exc_info()
    return "".join(traceback.format_exception(exc_type, exc_value, exc_traceback)).replace(
        "\t", "\n"
    )


from pathlib import Path

def switch_content_log(title: str):
    global content_handler

    path = Path("logs/content") / f"{title}.log"
    path.parent.mkdir(parents=True, exist_ok=True)

    with content_log_lock:
        content_handler.acquire()
        try:
            content_handler.flush()
            content_handler.close()
            content_handler.baseFilename = str(path.resolve())
            content_handler.stream = content_handler._open()
        finally:
            content_handler.release()
