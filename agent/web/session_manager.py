# -*- coding: utf-8 -*-
"""Session and task lifecycle for the single local Web UI user.

V1 supports exactly one active session and one active task. A second task is
rejected instead of silently overwriting the running one, and the agent thread
only ever advances an approval after a human clicked Approve.
"""

from __future__ import annotations

import asyncio
import threading
import time
import traceback
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent.core import MAX_HISTORY_MESSAGES, MIN_OUTPUT_TOKENS, MODES, AgentCore, TaskCancelled
from agent.web.approvals import ApprovalRegistry, BlockingApprovals
from agent.web.config import HISTORY_DIR, LOG_DIR, MODEL_CONFIG
from agent.web.history import HistoryStore
from agent.web.logging_setup import get_logger
from agent.web.websocket import EventHub

logger = get_logger("agent.session")

MAX_TRANSCRIPT = 300


class TaskBusy(RuntimeError):
    """Raised when a new task is submitted while another one is running."""


@dataclass
class TaskInfo:
    id: str
    mode: str
    text: str
    status: str = "running"
    phase: str = "starting"
    started_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    error: str | None = None
    tool_calls: int = 0
    approvals: int = 0
    thinking: bool = True
    planner_max_tokens: int = 0
    executor_max_tokens: int = 0
    auto_triage: bool = True
    needs_planning: bool | None = None
    auto_approve: bool = False
    long_text: bool = False
    document: str | None = field(default=None, repr=False)
    thinking_budget_chars: int = 2_500
    temperature: float = 0.2
    reasoning_effort: str = "high"
    advisor: bool = True
    web: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "mode": self.mode,
            "text": self.text,
            "status": self.status,
            "phase": self.phase,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "error": self.error,
            "tool_calls": self.tool_calls,
            "approvals": self.approvals,
            "thinking": self.thinking,
            "planner_max_tokens": self.planner_max_tokens,
            "executor_max_tokens": self.executor_max_tokens,
            "auto_triage": self.auto_triage,
            "needs_planning": self.needs_planning,
            "auto_approve": self.auto_approve,
            "long_text": self.long_text,
            "long_text_chars": len(self.document or "") if self.long_text else 0,
            "thinking_budget_chars": self.thinking_budget_chars,
            "temperature": self.temperature,
            "reasoning_effort": self.reasoning_effort,
            "advisor": self.advisor,
            "web": self.web,
        }


class SessionManager:
    def __init__(self, workspace: Path, hub: EventHub) -> None:
        self.workspace = Path(workspace).resolve()
        self.hub = hub
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.RLock()
        self.session_id = uuid.uuid4().hex
        self.created_at = time.time()
        self.busy = False
        self.default_thinking = True
        self.default_auto_triage = True
        self.task: TaskInfo | None = None
        self.transcript: list[dict[str, Any]] = []
        self.last_error: dict[str, Any] | None = None
        self._events: deque[dict[str, Any]] = deque(maxlen=200)

        self.registry = ApprovalRegistry(notify=self._approval_notify,
                                         audit_path=LOG_DIR / "auto_approve.log")
        self.history_store = HistoryStore(HISTORY_DIR)
        self.tasks_completed = 0
        self.core = AgentCore(
            self.workspace,
            approvals=BlockingApprovals(self.registry),
            event_sink=self._agent_event,
            stream=True,
        )
        self.total_tasks = 0

    # -- loop plumbing --------------------------------------------------
    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def _publish(self, event: dict[str, Any]) -> None:
        loop = self._loop
        if loop is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(self.hub.publish, event)
                return
            except RuntimeError:
                pass
        # No loop yet (unit tests / shutdown): events are still kept in
        # ``_events`` and reflected in the snapshot.
        return

    def _record_and_emit(self, event: dict[str, Any]) -> None:
        event = dict(event)
        event.setdefault("ts", time.time())
        event.setdefault("session_id", self.session_id)
        with self._lock:
            self._apply(event)
            self._events.append(event)
        self._publish(event)

    # -- state machine --------------------------------------------------
    def _apply(self, event: dict[str, Any]) -> None:
        """Update task/transcript state. Caller holds ``self._lock``."""
        kind = event.get("type")
        task = self.task
        if kind == "context_compacted":            # Archive the full session first, then continue in a fresh one so
            # the compressed summary is the only carried-over context.
            self._archive()
            self.session_id = uuid.uuid4().hex
            self.created_at = time.time()
            self.tasks_completed = 0
            self._append(
                "system",
                f"上下文超限：已将 {event.get('summarized')} 条旧消息压缩为 "
                f"{event.get('summary_chars')} 字摘要，并进入新会话（旧会话已归档）。",
                task.id if task else None,
            )
            return
        if kind == "task_started" and task is not None:
            task.status = "running"
            task.phase = "starting"
        elif kind == "project_started" and task is not None:
            task.phase = "project"
        elif kind == "project_planned" and task is not None:
            task.phase = "project"
            steps = event.get("steps") or []
            lines = [f"项目拆分：{len(steps)} 个批次"]
            for index, step in enumerate(steps, 1):
                lines.append(f"{index}. {step.get('title')} — {str(step.get('instruction') or '')[:120]}")
            self._append("plan", "\n".join(lines), task.id)
        elif kind == "batch_started" and task is not None:
            task.phase = "batch"
            self._append(
                "system",
                f"批次 {int(event.get('index', 0)) + 1}/{event.get('total')}：{event.get('title')}",
                task.id,
            )
        elif kind == "batch_completed" and task is not None:
            ok = event.get("status") == "completed"
            self._append(
                "system",
                f"批次 {int(event.get('index', 0)) + 1} {'完成' if ok else '失败'}（{event.get('chars', 0)} 字）",
                task.id,
            )
        elif kind == "project_finalizing" and task is not None:
            task.phase = "finalizing"
            self._append("system", f"所有批次结束，35B 正在汇总定稿（{event.get('batches')} 个批次）…", task.id)
        elif kind == "planner_started" and task is not None:
            task.phase = "planning"
        elif kind == "triage_decided" and task is not None:
            task.phase = "triaging"
            task.needs_planning = bool(event.get("needs_planning"))
        elif kind == "planner_skipped":
            self._append(
                "system",
                f"已跳过规划（{event.get('reason') or '简单任务'}），由 Qwen4 35B 直接执行。",
                task.id if task else None,
            )
        elif kind == "planner_completed" and task is not None:
            task.phase = "planned"
            plan = event.get("plan") or ""
            if plan:
                self._append("plan", plan, task.id)
        elif kind == "executor_started" and task is not None:
            task.phase = "executing"
        elif kind == "long_text_planned" and task is not None:
            task.phase = "long_text"
            method = {"planner": "35B 切分", "fallback": "自动分段", "single": "单段"}.get(
                str(event.get("method")), str(event.get("method"))
            )
            self._append(
                "system",
                f"长文本处理：共 {event.get('chunks')} 段（{method}），{event.get('total_chars')} 字符。",
                task.id,
            )
        elif kind == "chunk_started" and task is not None:
            task.phase = "long_text"
        elif kind == "chunk_completed" and task is not None:
            self._append(
                "system",
                f"第 {int(event.get('index', 0)) + 1}/{event.get('total')} 段完成（{event.get('chars', 0)} 字）。",
                task.id,
            )
        elif kind == "chunk_merge_started" and task is not None:
            task.phase = "long_text"
        elif kind == "tool_call" and task is not None:
            task.phase = "tool"
            task.tool_calls += 1
        elif kind == "approval_required" and task is not None:
            task.phase = "waiting_approval"
            task.approvals += 1
        elif kind == "approval_completed" and task is not None and task.status == "running":
            task.phase = "executing"
        elif kind == "agent_message":
            text = event.get("text") or ""
            if text:
                if task is not None:
                    task.phase = "executing"
                self._append("agent", text, task.id if task else None)
            elif event.get("warning"):
                self._append("system", str(event["warning"]), task.id if task else None)
        elif kind == "task_cancelled" and task is not None:
            task.status = "cancelled"
            task.phase = "done"
            self._append("system", "任务已停止。", task.id)
        elif kind == "task_completed" and task is not None:
            task.status = "completed"
            task.phase = "done"
            task.ended_at = time.time()
        elif kind == "task_error":
            message = event.get("message") or "未知错误"
            if task is not None:
                task.status = "error"
                task.phase = "failed"
                task.error = message
                task.ended_at = time.time()
            self.last_error = {
                "message": message,
                "type": event.get("error_type"),
                "task_id": event.get("task_id"),
                "ts": event.get("ts", time.time()),
            }
            self._append("error", message, task.id if task else None)

    def _append(self, role: str, text: str, task_id: str | None) -> None:
        self.transcript.append({
            "role": role,
            "text": text,
            "ts": time.time(),
            "task_id": task_id,
        })
        if len(self.transcript) > MAX_TRANSCRIPT:
            del self.transcript[: len(self.transcript) - MAX_TRANSCRIPT]

    def _approval_notify(self, kind: str, payload: dict[str, Any]) -> None:
        event = {"type": kind}
        event.update(payload)
        self._record_and_emit(event)

    def _agent_event(self, event: dict[str, Any]) -> None:
        self._record_and_emit(event)

    # -- tasks ----------------------------------------------------------
    def start_task(self, text: str, mode: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        mode = (mode or "deep").strip().lower()
        if mode not in MODES:
            raise ValueError(f"不支持的模式：{mode}（可选：{', '.join(MODES)}）")
        options = options or {}
        text = (text or "").strip()
        if not text and not options.get("long_text_document"):
            raise ValueError("任务内容不能为空。")
        self.core.load_context_limits()
        planner_cap = max(MIN_OUTPUT_TOKENS, self.core.planner_n_ctx - 256)
        executor_cap = max(MIN_OUTPUT_TOKENS, self.core.executor_n_ctx - 256)
        thinking = options.get("thinking")
        thinking = bool(self.default_thinking if thinking is None else thinking)
        planner_max = int(options.get("planner_max_tokens") or self.core.planner_max_tokens)
        executor_max = int(options.get("executor_max_tokens") or self.core.executor_max_tokens)
        planner_max = max(MIN_OUTPUT_TOKENS, min(planner_max, planner_cap))
        executor_max = max(MIN_OUTPUT_TOKENS, min(executor_max, executor_cap))
        auto_triage = options.get("auto_triage")
        auto_triage = bool(self.default_auto_triage if auto_triage is None else auto_triage)
        auto_approve = bool(options.get("auto_approve"))
        thinking_budget = options.get("thinking_budget_chars")
        thinking_budget = int(self.core.thinking_budget_chars if thinking_budget is None else thinking_budget)
        thinking_budget = max(0, min(thinking_budget, 50_000))
        temperature = options.get("temperature")
        temperature = float(self.core.temperature if temperature is None else temperature)
        temperature = max(0.0, min(temperature, 2.0))
        effort = str(options.get("reasoning_effort") or self.core.reasoning_effort or "high").lower()
        if effort not in ("off", "low", "high", "xhigh"):
            effort = "high"
        advisor = options.get("advisor")
        advisor = bool(self.core.advisor_enabled if advisor is None else advisor)
        web = options.get("web")
        web = bool(self.core.web_enabled if web is None else web)
        document = options.get("long_text_document")
        instruction = options.get("long_text_instruction")
        long_text = bool(document)
        if long_text:
            text = (instruction or "").strip() or "请处理这段长文本并给出要点。"
        with self._lock:
            if self.busy:
                raise TaskBusy("已有任务正在运行，请等待其完成或先拒绝待审批操作。")
            task = TaskInfo(
                id=uuid.uuid4().hex[:12], mode=mode, text=text,
                thinking=thinking,
                planner_max_tokens=planner_max,
                executor_max_tokens=executor_max,
                auto_triage=auto_triage,
                auto_approve=auto_approve,
                long_text=long_text,
                document=document if long_text else None,
                thinking_budget_chars=thinking_budget,
                temperature=temperature,
                reasoning_effort=effort,
                advisor=advisor,
                web=web,
            )
            self.task = task
            self.busy = True
            self.total_tasks += 1
            self._append("user", text, task.id)
            self.core.current_task_id = task.id
            self.core.clear_cancel()
            self.core.thinking = thinking
            self.core.thinking_budget_chars = thinking_budget
            self.core.temperature = temperature
            self.core.reasoning_effort = effort
            self.core.advisor_enabled = advisor
            self.core.web_enabled = web
            self.core.system_prompt = self.core.build_system_prompt()
            self.registry.set_auto_approve(auto_approve, task.id)
        self._record_and_emit({
            "type": "task_started",
            "task_id": task.id,
            "mode": mode,
            "text": text,
            "thinking": thinking,
            "planner_max_tokens": planner_max,
            "executor_max_tokens": executor_max,
            "auto_triage": auto_triage,
            "auto_approve": auto_approve,
            "long_text": long_text,
            "long_text_chars": len(document or "") if long_text else 0,
            "thinking_budget_chars": thinking_budget,
            "temperature": temperature,
            "reasoning_effort": effort,
            "advisor": advisor,
            "web": web,
            "model": MODEL_CONFIG["executor" if mode == "fast" else "planner"]["model"],
        })
        logger.info("task %s started mode=%s chars=%d", task.id, mode, len(text))
        thread = threading.Thread(target=self._worker, args=(task,), name=f"task-{task.id}", daemon=True)
        thread.start()
        return task.to_dict()

    def cancel(self) -> dict[str, Any]:
        """Stop the running task at the next safe point."""
        with self._lock:
            if not self.busy:
                raise TaskBusy("没有正在运行的任务。")
            self.core.cancel()
            self.registry.reject_all("任务已被用户停止")
            task_id = self.task.id if self.task else None
        self._append("system", "用户请求停止，正在中止当前任务…", task_id)
        return {"ok": True}

    def _worker(self, task: TaskInfo) -> None:
        started = time.perf_counter()
        try:
            if task.long_text:
                self.core.run_long_text(task.text, task.document or "", max_tokens=task.executor_max_tokens)
            elif task.mode == "project":
                self.core.run_project(task.text, max_tokens=task.executor_max_tokens)
            elif task.mode == "fast":
                self.core.ask_executor(task.text, max_tokens=task.executor_max_tokens)
            elif task.mode == "planner":
                self.core.planner(task.text, max_tokens=task.planner_max_tokens, raw=True)
            else:
                self.core.run_deep(
                    task.text,
                    planner_max_tokens=task.planner_max_tokens,
                    executor_max_tokens=task.executor_max_tokens,
                    auto_triage=task.auto_triage,
                )
        except TaskCancelled:
            logger.info("task %s cancelled by user", task.id)
            self._record_and_emit({"type": "task_cancelled", "task_id": task.id})
        except Exception as exc:  # surfaced to the UI, traceback only in the log
            logger.error("task %s failed: %s", task.id, type(exc).__name__)
            logger.debug("task %s traceback:\n%s", task.id, traceback.format_exc())
            self._record_and_emit({
                "type": "task_error",
                "task_id": task.id,
                "error_type": type(exc).__name__,
                "message": str(exc),
            })
        else:
            elapsed = int((time.perf_counter() - started) * 1000)
            logger.info("task %s completed in %d ms", task.id, elapsed)
            self._record_and_emit({
                "type": "task_completed",
                "task_id": task.id,
                "mode": task.mode,
                "elapsed_ms": elapsed,
            })
        finally:
            with self._lock:
                self.busy = False
                self.core.current_task_id = None
                status = task.status
            self.registry.set_auto_approve(False)
            self._record_and_emit({"type": "task_finished", "task_id": task.id, "status": status})
            self.tasks_completed += 1
            self._archive()

    # -- archive --------------------------------------------------------
    def _archive(self) -> None:
        with self._lock:
            if not self.transcript:
                return
            data = {
                "id": self.session_id,
                "created_at": self.created_at,
                "updated_at": time.time(),
                "title": next((t["text"] for t in self.transcript if t["role"] == "user"), "未命名会话")[:80],
                "transcript": [dict(item) for item in self.transcript],
                "history": [dict(item) for item in self.core.history],
                "context_summary": self.core.context_summary,
                "tasks": self.tasks_completed,
            }
        try:
            self.history_store.save(data)
        except Exception:
            logger.exception("failed to archive session %s", self.session_id)

    def list_history(self, limit: int = 50) -> list[dict[str, Any]]:
        sessions = self.history_store.list(limit)
        # Include the live session summary so the UI always shows current work.
        with self._lock:
            if self.transcript and not any(item["id"] == self.session_id for item in sessions):
                sessions.insert(0, {
                    "id": self.session_id,
                    "title": next((t["text"] for t in self.transcript if t["role"] == "user"), "未命名会话")[:80],
                    "created_at": self.created_at,
                    "updated_at": time.time(),
                    "tasks": self.tasks_completed,
                    "messages": len(self.transcript),
                    "live": True,
                })
        return sessions

    def load_history(self, session_id: str) -> dict[str, Any] | None:
        return self.history_store.load(session_id)

    def delete_history(self, session_id: str) -> bool:
        if session_id == self.session_id:
            raise TaskBusy("不能删除当前正在使用的会话。")
        return self.history_store.delete(session_id)

    def delete_history_many(self, session_ids: list[str]) -> dict[str, Any]:
        removed = [sid for sid in session_ids if sid != self.session_id]
        kept = [sid for sid in session_ids if sid == self.session_id]
        deleted = self.history_store.delete_many(removed)
        skipped = [sid for sid in removed if sid not in deleted] + kept
        return {"deleted": deleted, "skipped": skipped}

    def restore(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            if self.busy:
                raise TaskBusy("任务仍在运行，无法切换历史会话。")
            if session_id == self.session_id:
                return self.snapshot()
        data = self.history_store.load(session_id)
        if not data:
            raise ValueError("历史会话不存在或已损坏。")
        with self._lock:
            self.session_id = str(data.get("id") or session_id)
            self.created_at = float(data.get("created_at") or time.time())
            self.transcript = [dict(item) for item in (data.get("transcript") or [])][-MAX_TRANSCRIPT:]
            self.core.history = [dict(item) for item in (data.get("history") or [])][-MAX_HISTORY_MESSAGES:]
            self.core.context_summary = str(data.get("context_summary") or "")[:2_000]
            self.core.system_prompt = self.core.build_system_prompt()
            self.tasks_completed = int(data.get("tasks") or 0)
            self.task = None
            self.last_error = None
            self.core.current_task_id = None
        self._record_and_emit({"type": "session_restored", "session_id": self.session_id})
        logger.info("restored session %s", self.session_id)
        return self.snapshot()

    # -- controls -------------------------------------------------------
    def reset(self) -> dict[str, Any]:
        with self._lock:
            if self.busy:
                raise TaskBusy("任务仍在运行，无法重置会话。请等待完成或先拒绝待审批操作。")
        self._archive()
        with self._lock:
            self.core.history.clear()
            self.core.context_summary = ""
            self.core.system_prompt = self.core.build_system_prompt()
            self.transcript.clear()
            self.task = None
            self.last_error = None
            self.session_id = uuid.uuid4().hex
            self.created_at = time.time()
            self.tasks_completed = 0
            self.core.current_task_id = None
        self.registry.clear()
        self._record_and_emit({"type": "session_reset", "session_id": self.session_id})
        logger.info("session reset -> %s", self.session_id)
        return self.snapshot()

    def abort(self) -> dict[str, Any]:
        """Reject every pending approval so a stuck task can finish."""
        count = self.registry.reject_all("rejected by user abort")
        logger.info("abort requested: %d pending approvals rejected", count)
        return {"rejected": count}

    # -- snapshot -------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            task = self.task.to_dict() if self.task else None
            transcript = list(self.transcript)
            busy = self.busy
            last_error = dict(self.last_error) if self.last_error else None
        return {
            "session_id": self.session_id,
            "created_at": self.created_at,
            "busy": busy,
            "task": task,
            "transcript": transcript,
            "pending_approvals": self.registry.pending(),
            "recent_approvals": self.registry.recent(10),
            "last_error": last_error,
            "workspace": str(self.workspace),
            "models": MODEL_CONFIG,
            "limits": {
                "n_ctx": self.core.n_ctx,
                "planner_n_ctx": self.core.planner_n_ctx,
                "executor_n_ctx": self.core.executor_n_ctx,
                "planner_max_tokens": self.core.planner_max_tokens,
                "executor_max_tokens": self.core.executor_max_tokens,
                "thinking": self.default_thinking,
                "auto_triage": self.default_auto_triage,
                "min_output_tokens": MIN_OUTPUT_TOKENS,
            },
            "total_tasks": self.total_tasks,
            "tasks_completed": self.tasks_completed,
            "event_count": len(self._events),
        }
