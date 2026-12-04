# -*- coding: utf-8 -*-
"""On-disk archive of chat sessions.

Each session is stored as ``history/session_<id>.json`` and contains the UI
transcript plus the agent's message history, so a restored session can be
continued without losing context.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from agent.web.logging_setup import get_logger

logger = get_logger("agent.history")

MAX_SESSIONS = 100
MAX_FILE_BYTES = 4_000_000
_ID_RE = re.compile(r"^[0-9a-f]{8,32}$")


class HistoryStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _path(self, session_id: str) -> Path:
        if not _ID_RE.match(session_id or ""):
            raise ValueError("非法的会话 ID")
        return self.root / f"session_{session_id}.json"

    def save(self, session: dict[str, Any]) -> None:
        session_id = str(session.get("id") or "")
        path = self._path(session_id)
        payload = json.dumps(session, ensure_ascii=False, separators=(",", ":"))
        if len(payload.encode("utf-8")) > MAX_FILE_BYTES:
            logger.warning("history session %s exceeds size limit; transcript truncated", session_id)
            session = dict(session)
            session["transcript"] = (session.get("transcript") or [])[-50:]
            session["history"] = (session.get("history") or [])[-8:]
            payload = json.dumps(session, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            temp = path.with_suffix(".json.tmp")
            temp.write_text(payload, encoding="utf-8")
            os.replace(temp, path)
        self._prune()

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            files = sorted(self.root.glob("session_*.json"),
                           key=lambda item: item.stat().st_mtime, reverse=True)
        sessions: list[dict[str, Any]] = []
        for path in files[: max(1, min(limit, MAX_SESSIONS))]:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            transcript = data.get("transcript") or []
            first_user = next((t.get("text", "") for t in transcript if t.get("role") == "user"), "")
            sessions.append({
                "id": data.get("id"),
                "title": (data.get("title") or first_user or "未命名会话")[:80],
                "created_at": data.get("created_at"),
                "updated_at": data.get("updated_at"),
                "tasks": data.get("tasks", 0),
                "messages": len(transcript),
                "preview": (first_user or "")[:120],
            })
        return sessions

    def load(self, session_id: str) -> dict[str, Any] | None:
        try:
            path = self._path(session_id)
        except ValueError:
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def delete(self, session_id: str) -> bool:
        try:
            path = self._path(session_id)
        except ValueError:
            return False
        try:
            path.unlink()
            return True
        except OSError:
            return False

    def delete_many(self, session_ids: list[str]) -> list[str]:
        removed: list[str] = []
        for session_id in session_ids:
            if self.delete(session_id):
                removed.append(session_id)
        return removed

    def _prune(self) -> None:
        with self._lock:
            files = sorted(self.root.glob("session_*.json"),
                           key=lambda item: item.stat().st_mtime, reverse=True)
            for path in files[MAX_SESSIONS:]:
                try:
                    path.unlink()
                except OSError:
                    pass
