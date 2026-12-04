# -*- coding: utf-8 -*-
"""FastAPI application for the local Web UI.

Run with::

    python -m agent.web.app                # http://127.0.0.1:3000
    python -m agent.web.app --port 3001

The server only ever binds a loopback address unless the operator explicitly
sets ``LOCALAI_ALLOW_NONLOCAL=1``; the browser never talks to the model ports.
"""

from __future__ import annotations

import argparse
import asyncio
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

# Allow ``python agent\web\app.py`` in addition to ``python -m agent.web.app``.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agent.web.api import router as api_router  # noqa: E402
from agent.web.config import (  # noqa: E402
    APP_VERSION,
    DEFAULT_HOST,
    DEFAULT_PORT,
    WEB_DIR,
    WORKSPACE_ROOT,
)
from agent.web.logging_setup import configure_logging, get_logger  # noqa: E402
from agent.web.model_control import ModelController  # noqa: E402
from agent.web.session_manager import SessionManager  # noqa: E402
from agent.web.websocket import EventHub  # noqa: E402

logger = get_logger("agent.web")

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
LOOPBACK_NAMES = {"127.0.0.1", "localhost", "::1", "[::1]"}


def host_allowed(host_header: str, port: int) -> bool:
    """Reject requests whose Host header is not our own loopback origin.

    This blocks DNS-rebinding pages that resolve an attacker domain to
    127.0.0.1: the browser would send that domain as the Host header.
    """
    host = (host_header or "").strip().lower()
    if not host:
        return False
    if host in {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}:
        return True
    return host in LOOPBACK_NAMES


def origin_allowed(origin: str, port: int) -> bool:
    """Only allow same-origin browser requests (defeats cross-site CSRF)."""
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    if (parsed.hostname or "").lower() not in LOOPBACK_HOSTS:
        return False
    return parsed.port in (None, port)


def build_csp(port: int) -> str:
    return (
        "default-src 'self'; "
        "img-src 'self' data:; "
        "style-src 'self'; "
        "script-src 'self'; "
        "object-src 'none'; "
        f"connect-src 'self' ws://127.0.0.1:{port} ws://localhost:{port}; "
        "base-uri 'none'; "
        "form-action 'none'; "
        "frame-ancestors 'none'"
    )


def create_app(workspace: Path | None = None, port: int = DEFAULT_PORT) -> FastAPI:
    configure_logging()
    root = Path(workspace).expanduser().resolve() if workspace else WORKSPACE_ROOT
    root.mkdir(parents=True, exist_ok=True)
    WEB_DIR.mkdir(parents=True, exist_ok=True)

    hub = EventHub()
    manager = SessionManager(root, hub)
    models = ModelController()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        loop = asyncio.get_running_loop()
        manager.bind_loop(loop)
        logger.info(
            "web ui ready | workspace=%s | clients=%d",
            root,
            hub.client_count,
        )
        yield
        pending = len(manager.registry.pending())
        if pending:
            logger.warning("%d approval(s) still pending at shutdown; nothing was auto-approved", pending)
        logger.info("web ui stopped")

    app = FastAPI(
        title="Local Hybrid Coding Agent",
        version=APP_VERSION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.hub = hub
    app.state.manager = manager
    app.state.models = models
    csp = build_csp(port)

    # -- security guard: Host / Origin / browser metadata ----------------
    @app.middleware("http")
    async def security_guard(request: Request, call_next):
        if not host_allowed(request.headers.get("host", ""), port):
            return JSONResponse(
                status_code=403,
                content={"error": {"message": "不受信任的 Host，请求已拒绝。", "status": 403}},
            )
        origin = request.headers.get("origin")
        if origin and not origin_allowed(origin, port):
            return JSONResponse(
                status_code=403,
                content={"error": {"message": "跨站请求已拒绝。", "status": 403}},
            )
        fetch_site = request.headers.get("sec-fetch-site")
        if fetch_site and fetch_site not in ("same-origin", "none"):
            return JSONResponse(
                status_code=403,
                content={"error": {"message": "跨站请求已拒绝。", "status": 403}},
            )
        response = await call_next(request)
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Content-Security-Policy", csp)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    # -- error normalisation: every failure becomes {"error": {...}} -----
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"message": str(exc.detail), "status": exc.status_code}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        first = (exc.errors() or [{}])[0]
        location = ".".join(str(part) for part in first.get("loc", ()) if part != "body")
        message = f"请求参数不合法：{location or 'body'} {first.get('msg', '')}".strip()
        return JSONResponse(status_code=400, content={"error": {"message": message, "status": 400}})

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error at %s", request.url.path)
        return JSONResponse(
            status_code=500,
            content={"error": {"message": f"服务器内部错误：{type(exc).__name__}: {exc}", "status": 500}},
        )

    app.include_router(api_router)

    # -- WebSocket ------------------------------------------------------
    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        # Browsers always send Origin on WebSocket handshakes, so a foreign
        # page cannot subscribe to task events or learn approval ids.
        origin = websocket.headers.get("origin")
        host = websocket.headers.get("host", "")
        if not host_allowed(host, port) or (origin and not origin_allowed(origin, port)):
            logger.warning("rejected websocket handshake (origin=%s host=%s)", origin, host)
            await websocket.close(code=1008)
            return
        await websocket.accept()
        queue = hub.subscribe()
        logger.info("ws client connected (clients=%d)", hub.client_count)
        try:
            await websocket.send_json({"type": "snapshot", "ts": manager.created_at, "data": manager.snapshot()})

            async def sender() -> None:
                while True:
                    event = await queue.get()
                    await websocket.send_json(event)

            async def receiver() -> None:
                while True:
                    # Client heartbeats keep the connection observable; any
                    # message is ignored, none of them can change approvals.
                    await websocket.receive_text()

            send_task = asyncio.create_task(sender())
            recv_task = asyncio.create_task(receiver())
            done, pending = await asyncio.wait({send_task, recv_task}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in done:
                with_error = task.exception()
                if with_error and not isinstance(with_error, WebSocketDisconnect):
                    logger.debug("ws task ended: %s", with_error)
        except WebSocketDisconnect:
            pass
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("ws connection error: %s", exc)
        finally:
            hub.unsubscribe(queue)
            logger.info("ws client disconnected (clients=%d)", hub.client_count)

    # -- static front end (registered last so /api and /ws win) ----------
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
    return app


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((host, port))
        except OSError:
            return True
    return False


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local Hybrid Coding Agent Web UI (127.0.0.1 only)")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Bind address; must stay a loopback address")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="TCP port (default 3000)")
    parser.add_argument("--workspace", default=str(WORKSPACE_ROOT), help="Workspace root the UI may access")
    args = parser.parse_args(argv)

    import os

    if args.host not in LOOPBACK_HOSTS and os.environ.get("LOCALAI_ALLOW_NONLOCAL") != "1":
        print(f"[ERROR] 拒绝绑定 {args.host}：Web UI 只允许本机访问（127.0.0.1）。", file=sys.stderr)
        print("        如确实需要局域网访问，请设置 LOCALAI_ALLOW_NONLOCAL=1 并自行承担风险。", file=sys.stderr)
        return 2

    if _port_in_use(args.host, args.port):
        print(f"[ERROR] 端口 {args.port} 已被占用（{args.host}:{args.port}）。", file=sys.stderr)
        print("        请关闭占用该端口的程序，或用 --port 指定其他端口。", file=sys.stderr)
        return 3

    app = create_app(Path(args.workspace), port=args.port)
    print(f"Local Hybrid Coding Agent Web UI")
    print(f"  URL       : http://{args.host}:{args.port}")
    print(f"  Workspace : {Path(args.workspace).resolve()}")
    print("  Press Ctrl+C (or close this window) to stop.\n")

    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, log_config=None, access_log=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
