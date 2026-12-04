# -*- coding: utf-8 -*-
"""HTTP API of the local Web UI.

All handlers are thin: validation happens here, the shared agent core stays
untouched and every privileged action goes through the approval registry.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from agent.web.approvals import ApprovalAlreadyDecided, ApprovalNotFound
from agent.core import MIN_OUTPUT_TOKENS
from agent.web.config import APP_VERSION, MAX_MESSAGE_CHARS, MODEL_CONFIG
from agent.web.session_manager import SessionManager, TaskBusy
from agent.web.workspace import (
    WorkspaceError,
    list_directory,
    read_text_file,
    save_text_file,
)

router = APIRouter(prefix="/api")


# --------------------------------------------------------------------------
# Request models
# --------------------------------------------------------------------------

class ChatRequest(BaseModel):
    message: str = Field(default="", max_length=MAX_MESSAGE_CHARS)
    mode: str = Field(default="deep")
    thinking: bool | None = None
    auto_triage: bool | None = None
    auto_approve: bool | None = None
    planner_max_tokens: int | None = Field(default=None, ge=MIN_OUTPUT_TOKENS, le=65_536)
    executor_max_tokens: int | None = Field(default=None, ge=MIN_OUTPUT_TOKENS, le=65_536)
    thinking_budget_chars: int | None = Field(default=None, ge=0, le=50_000)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    reasoning_effort: str | None = Field(default=None, pattern="^(off|low|high|xhigh)$")
    advisor: bool | None = None
    web: bool | None = None
    long_text_instruction: str | None = Field(default=None, max_length=MAX_MESSAGE_CHARS)
    long_text_document: str | None = Field(default=None, max_length=200_000)


class SaveRequest(BaseModel):
    path: str = Field(..., min_length=1)
    content: str = Field(default="")
    expected_sha256: str | None = None


class HistoryDeleteRequest(BaseModel):
    ids: list[str] = Field(..., min_length=1, max_length=100)


class ModelStartRequest(BaseModel):
    ngl: int | None = Field(default=None, ge=0, le=99)


class PlannerGpuRequest(BaseModel):
    enabled: bool
    ngl: int = Field(default=12, ge=1, le=20)


def manager_of(request: Request) -> SessionManager:
    return request.app.state.manager


def _workspace_error(exc: WorkspaceError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


# --------------------------------------------------------------------------
# Health / session
# --------------------------------------------------------------------------

@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    models = await asyncio.to_thread(manager.core.check_models, 2.5)
    await asyncio.to_thread(manager.core.load_context_limits)
    return {
        "web": "ok",
        "version": APP_VERSION,
        "time": time.time(),
        "busy": manager.busy,
        "workspace": str(manager.workspace),
        "session_id": manager.session_id,
        "models": models,
        "model_config": MODEL_CONFIG,
        "limits": {
            "n_ctx": manager.core.n_ctx,
            "planner_n_ctx": manager.core.planner_n_ctx,
            "executor_n_ctx": manager.core.executor_n_ctx,
            "planner_max_tokens": manager.core.planner_max_tokens,
            "executor_max_tokens": manager.core.executor_max_tokens,
            "thinking": manager.default_thinking,
            "auto_triage": manager.default_auto_triage,
            "min_output_tokens": MIN_OUTPUT_TOKENS,
        },
        "pending_approvals": len(manager.registry.pending()),
    }


@router.get("/session")
def session_snapshot(request: Request) -> dict[str, Any]:
    return manager_of(request).snapshot()


@router.get("/models")
async def models(request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    return {"models": await asyncio.to_thread(manager.core.check_models, 2.5)}


@router.get("/models/status")
def model_status(request: Request) -> dict[str, Any]:
    controller = request.app.state.models
    return {"models": controller.status(), "operations": {m["name"]: controller.operation(m["name"]) for m in controller.status()}}


@router.post("/models/{name}/start")
def model_start(name: str, payload: ModelStartRequest, request: Request) -> dict[str, Any]:
    try:
        return request.app.state.models.submit(name, "start", payload.ngl)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/models/planner/gpu")
def planner_gpu(payload: PlannerGpuRequest, request: Request) -> dict[str, Any]:
    try:
        return request.app.state.models.set_planner_gpu(payload.enabled, payload.ngl)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/models/{name}/stop")
def model_stop(name: str, request: Request) -> dict[str, Any]:
    try:
        return request.app.state.models.submit(name, "stop")
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --------------------------------------------------------------------------
# History / archive
# --------------------------------------------------------------------------

@router.get("/history")
def history_list(request: Request, limit: int = Query(default=50, ge=1, le=100)) -> dict[str, Any]:
    return {"sessions": manager_of(request).list_history(limit)}


@router.post("/history/batch-delete")
def history_batch_delete(payload: HistoryDeleteRequest, request: Request) -> dict[str, Any]:
    result = manager_of(request).delete_history_many(payload.ids)
    return {"ok": True, **result}


@router.get("/history/{session_id}")
def history_detail(session_id: str, request: Request) -> dict[str, Any]:
    data = manager_of(request).load_history(session_id)
    if data is None:
        raise HTTPException(status_code=404, detail="历史会话不存在。")
    return {"session": data}


@router.post("/history/{session_id}/restore")
def history_restore(session_id: str, request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    try:
        snapshot = manager.restore(session_id)
    except TaskBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True, "snapshot": snapshot}


@router.delete("/history/{session_id}")
def history_delete(session_id: str, request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    try:
        deleted = manager.delete_history(session_id)
    except TaskBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="历史会话不存在。")
    return {"ok": True}


# --------------------------------------------------------------------------
# Chat
# --------------------------------------------------------------------------

@router.post("/chat")
def chat(payload: ChatRequest, request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    if not (payload.message or "").strip() and not payload.long_text_document:
        raise HTTPException(status_code=400, detail="任务内容不能为空。")
    try:
        task = manager.start_task(payload.message, payload.mode, {
            "thinking": payload.thinking,
            "auto_triage": payload.auto_triage,
            "auto_approve": payload.auto_approve,
            "planner_max_tokens": payload.planner_max_tokens,
            "executor_max_tokens": payload.executor_max_tokens,
            "thinking_budget_chars": payload.thinking_budget_chars,
            "temperature": payload.temperature,
            "reasoning_effort": payload.reasoning_effort,
            "advisor": payload.advisor,
            "web": payload.web,
            "long_text_instruction": payload.long_text_instruction,
            "long_text_document": payload.long_text_document,
        })
    except TaskBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "task": task}


@router.post("/cancel")
def cancel(request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    try:
        return manager.cancel()
    except TaskBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/reset")
def reset(request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    try:
        snapshot = manager.reset()
    except TaskBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True, "snapshot": snapshot}


@router.post("/task/abort")
def abort(request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    return {"ok": True, **manager.abort()}


# --------------------------------------------------------------------------
# Workspace
# --------------------------------------------------------------------------

@router.get("/workspace/tree")
def workspace_tree(request: Request, path: str = Query(default=".")) -> dict[str, Any]:
    manager = manager_of(request)
    try:
        return list_directory(manager.workspace, path)
    except WorkspaceError as exc:
        raise _workspace_error(exc) from exc


@router.get("/workspace/file")
def workspace_file(request: Request, path: str = Query(..., min_length=1)) -> dict[str, Any]:
    manager = manager_of(request)
    try:
        return read_text_file(manager.workspace, path)
    except WorkspaceError as exc:
        raise _workspace_error(exc) from exc


@router.post("/workspace/save")
def workspace_save(payload: SaveRequest, request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    try:
        result = save_text_file(manager.workspace, payload.path, payload.content, payload.expected_sha256)
    except WorkspaceError as exc:
        raise _workspace_error(exc) from exc
    return {"ok": True, **result}


# --------------------------------------------------------------------------
# Approvals
# --------------------------------------------------------------------------

@router.get("/approvals")
def approvals(request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    return {
        "pending": manager.registry.pending(),
        "recent": manager.registry.recent(20),
    }


@router.post("/approvals/{approval_id}/approve")
def approve(approval_id: str, request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    try:
        record = manager.registry.decide(approval_id, True)
    except ApprovalNotFound as exc:
        raise HTTPException(status_code=404, detail="审批 ID 不存在或已过期。") from exc
    except ApprovalAlreadyDecided as exc:
        raise HTTPException(status_code=409, detail="该操作已经处理过，无法重复审批。") from exc
    return {"ok": True, "approval": record.public()}


@router.post("/approvals/{approval_id}/reject")
def reject(approval_id: str, request: Request) -> dict[str, Any]:
    manager = manager_of(request)
    try:
        record = manager.registry.decide(approval_id, False)
    except ApprovalNotFound as exc:
        raise HTTPException(status_code=404, detail="审批 ID 不存在或已过期。") from exc
    except ApprovalAlreadyDecided as exc:
        raise HTTPException(status_code=409, detail="该操作已经处理过，无法重复审批。") from exc
    return {"ok": True, "approval": record.public()}
