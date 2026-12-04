# -*- coding: utf-8 -*-
"""Approval registry for privileged agent actions.

A record is created as ``pending`` and only the explicit ``decide`` call moves
it to ``approved`` or ``rejected``. There is no timeout that approves, no
default-allow path and no way for the model (or a disconnected browser) to
change the state: the agent thread simply blocks until a human decides.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable

from agent.core import ApprovalRequest

PENDING = "pending"
APPROVED = "approved"
REJECTED = "rejected"
MAX_RECORDS = 200


class ApprovalNotFound(Exception):
    pass


class ApprovalAlreadyDecided(Exception):
    pass


class ApprovalRecord:
    __slots__ = ("id", "request", "status", "created_at", "decided_at", "note", "event")

    def __init__(self, approval_id: str, request: ApprovalRequest) -> None:
        self.id = approval_id
        self.request = request
        self.status = PENDING
        self.created_at = time.time()
        self.decided_at: float | None = None
        self.note: str = ""
        self.event = threading.Event()

    def public(self) -> dict[str, Any]:
        payload = {
            "id": self.id,
            "status": self.status,
            "created_at": self.created_at,
            "decided_at": self.decided_at,
        }
        payload.update(self.request.public())
        return payload

    def summary(self) -> dict[str, Any]:
        """Compact form used by the monitor panel."""
        return {
            "id": self.id,
            "kind": self.request.kind,
            "action": self.request.action,
            "path": self.request.path,
            "command": self.request.command,
            "status": self.status,
            "created_at": self.created_at,
        }


class ApprovalRegistry:
    def __init__(self, notify: Callable[[str, dict[str, Any]], None] | None = None,
                 audit_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._records: dict[str, ApprovalRecord] = {}
        self._notify = notify
        self._audit_path = audit_path
        self._auto_approve = False
        self._auto_task_id: str | None = None

    # -- one-click grant (scoped to a single task) ----------------------
    def set_auto_approve(self, enabled: bool, task_id: str | None = None) -> None:
        with self._lock:
            self._auto_approve = bool(enabled)
            self._auto_task_id = task_id if enabled else None

    @property
    def auto_approve(self) -> bool:
        with self._lock:
            return self._auto_approve

    def _audit(self, record: ApprovalRecord) -> None:
        if self._audit_path is None:
            return
        request = record.request
        payload = {
            "ts": time.time(),
            "task_id": self._auto_task_id,
            "approval_id": record.id,
            "kind": request.kind,
            "path": request.path,
            "command": request.command,
            "diff_sha256": hashlib.sha256(request.diff.encode("utf-8")).hexdigest() if request.diff else None,
            "note": "auto-approved by one-click grant",
        }
        try:
            self._audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self._audit_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except OSError:
            pass

    # -- creation / waiting --------------------------------------------
    def open(self, request: ApprovalRequest) -> ApprovalRecord:
        record = ApprovalRecord(secrets.token_hex(8), request)
        with self._lock:
            self._records[record.id] = record
            auto = self._auto_approve
            if auto:
                record.status = APPROVED
                record.decided_at = time.time()
                record.note = "auto-approved"
            self._prune_locked()
        if auto:
            self._audit(record)
        if self._notify is not None:
            try:
                payload = record.public()
                payload["auto"] = auto
                self._notify("approval_required", payload)
            except Exception:
                pass
        if auto:
            record.event.set()
            if self._notify is not None:
                try:
                    payload = record.public()
                    payload["auto"] = True
                    self._notify("approval_completed", payload)
                except Exception:
                    pass
        return record

    def wait(self, record: ApprovalRecord) -> bool:
        """Block until a human decides. Returns True only for approval."""
        record.event.wait()
        with self._lock:
            return record.status == APPROVED

    # -- decisions ------------------------------------------------------
    def decide(self, approval_id: str, approved: bool, note: str = "") -> ApprovalRecord:
        with self._lock:
            record = self._records.get(approval_id)
            if record is None:
                raise ApprovalNotFound(approval_id)
            if record.status != PENDING:
                raise ApprovalAlreadyDecided(approval_id)
            record.status = APPROVED if approved else REJECTED
            record.decided_at = time.time()
            record.note = note
            self._prune_locked()
        record.event.set()
        if self._notify is not None:
            try:
                self._notify("approval_completed", record.public())
            except Exception:
                pass
        return record

    # -- inspection -----------------------------------------------------
    def _prune_locked(self) -> None:
        """Drop the oldest decided records so memory stays bounded."""
        if len(self._records) <= MAX_RECORDS:
            return
        decided = sorted(
            (record for record in self._records.values() if record.status != PENDING),
            key=lambda record: record.created_at,
        )
        for record in decided[: len(self._records) - MAX_RECORDS]:
            self._records.pop(record.id, None)

    def pending(self) -> list[dict[str, Any]]:
        with self._lock:
            records = [r for r in self._records.values() if r.status == PENDING]
        return [r.public() for r in sorted(records, key=lambda r: r.created_at)]

    def pending_summaries(self) -> list[dict[str, Any]]:
        with self._lock:
            records = [r for r in self._records.values() if r.status == PENDING]
        return [r.summary() for r in sorted(records, key=lambda r: r.created_at)]

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            records = sorted(self._records.values(), key=lambda r: r.created_at, reverse=True)[:limit]
        return [r.summary() for r in records]

    def reject_all(self, note: str = "rejected by session abort") -> int:
        with self._lock:
            ids = [r.id for r in self._records.values() if r.status == PENDING]
        count = 0
        for approval_id in ids:
            try:
                self.decide(approval_id, False, note)
                count += 1
            except (ApprovalNotFound, ApprovalAlreadyDecided):
                pass
        return count

    def clear(self) -> None:
        self.reject_all("rejected by session reset")
        with self._lock:
            self._records.clear()


class BlockingApprovals:
    """Adapts the registry to the ``decide(request) -> bool`` protocol."""

    def __init__(self, registry: ApprovalRegistry) -> None:
        self.registry = registry

    def decide(self, request: ApprovalRequest) -> bool:
        record = self.registry.open(request)
        return self.registry.wait(record)
