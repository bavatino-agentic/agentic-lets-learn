"""Shared, privacy-conscious runtime issue logging."""

import logging
import threading
from pathlib import Path


ISSUE_LOG_PATH = Path(__file__).resolve().parents[2] / "issue.log"
_handler_lock = threading.Lock()


def get_issue_logger():
    logger = logging.getLogger("lets_talk.issues")
    with _handler_lock:
        if not logger.handlers:
            handler = logging.FileHandler(ISSUE_LOG_PATH, encoding="utf-8")
            handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)s [%(process)d] %(message)s")
            )
            logger.addHandler(handler)
            logger.setLevel(logging.ERROR)
            logger.propagate = False
    return logger
