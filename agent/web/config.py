# -*- coding: utf-8 -*-
"""Paths and defaults for the local Web UI.

Everything is derived from the repository layout, never from the current
working directory, so the app behaves the same when started by the .bat file,
by ``python -m agent.web.app`` or from an IDE.
"""

from __future__ import annotations

import os
from pathlib import Path

from agent.core import (
    DEFAULT_FAST_MODEL,
    DEFAULT_FAST_URL,
    DEFAULT_PLANNER_MODEL,
    DEFAULT_PLANNER_URL,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = Path(os.environ.get("LOCALAI_WORKSPACE") or PROJECT_ROOT).expanduser().resolve()
WEB_DIR = PROJECT_ROOT / "web"
LOG_DIR = PROJECT_ROOT / "logs"
HISTORY_DIR = PROJECT_ROOT / "history"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 3000

APP_VERSION = "1.0.0"

MODEL_CONFIG = {
    "executor": {"label": "Qwen4 35B", "model": DEFAULT_FAST_MODEL, "url": DEFAULT_FAST_URL},
    "planner": {"label": "Qwen4 35B", "model": DEFAULT_PLANNER_MODEL, "url": DEFAULT_PLANNER_URL},
}

MAX_MESSAGE_CHARS = 32_000
