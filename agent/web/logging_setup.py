# -*- coding: utf-8 -*-
"""Rotating file logging for the Web UI.

Only operational metadata is logged: timestamps, task ids, phases, error types
and tracebacks. File contents, prompts and command payloads are deliberately
not written to the log file.
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from agent.web.config import LOG_DIR

_configured = False
FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def configure_logging(level: int = logging.INFO) -> None:
    global _configured
    if _configured:
        return
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(level)

    file_handler = RotatingFileHandler(
        LOG_DIR / "web_ui.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(logging.Formatter(FORMAT))

    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(FORMAT))

    root.addHandler(file_handler)
    root.addHandler(console)

    # uvicorn keeps its own loggers; let them propagate to the same handlers.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    _configured = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
