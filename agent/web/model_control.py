# -*- coding: utf-8 -*-
"""Start/stop the two llama-server processes from the Web UI."""

from __future__ import annotations

import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from agent.core import http_json
from agent.web.config import LOG_DIR, MODEL_CONFIG, PROJECT_ROOT

ENGRAM_PATH = PROJECT_ROOT / "models" / "Qwen4-35B-A3B-GGUF" / "engram" / "Qwen4-35B-A3B-engram-IQ4_NL.gguf_file"


def _find_cuda_server() -> Path:
    for folder in ("llama-qwen4-cuda", "llama-qwen4-vulkan", "llama-qwen4"):
        root = PROJECT_ROOT / "tools" / folder
        if root.exists():
            found = sorted(root.rglob("llama-server.exe"))
            if found:
                return found[0]
    return PROJECT_ROOT / "tools" / "llama-cuda" / "bin" / "llama-server.exe"


CUDA_SERVER = _find_cuda_server()
CPU_SERVER = shutil.which("llama-server") or ""

MODELS: dict[str, dict[str, Any]] = {
    "executor": {
        "label": "Qwen4 35B",
        "port": 8080,
        "ctx": 65536,
        "alias": MODEL_CONFIG["executor"]["model"],
        "model": PROJECT_ROOT / "models" / "Qwen4-35B-A3B-GGUF" / "UD-IQ4_XS" / "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
        "extra": ["-ngl", "99", "-ncmoe", "41", "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0", "-ot", "per_layer_token_embd=CPU"],
    },
}


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.8)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _pid_on_port(port: int) -> int | None:
    """Find the listening PID without relying on piped stdout (sandbox-safe)."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    temp = LOG_DIR / "_netstat.tmp"
    try:
        subprocess.run(
            ["cmd", "/c", f"netstat -ano -p tcp > {temp}"],
            timeout=8, creationflags=subprocess.CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        output = temp.read_text(encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        try:
            temp.unlink()
        except OSError:
            pass
    for line in output.splitlines():
        if f":{port}" in line and "LISTENING" in line:
            try:
                return int(line.split()[-1])
            except (ValueError, IndexError):
                continue
    return None


class ModelController:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._planner_gpu_ngl = 0
        self._operations: dict[str, dict[str, Any]] = {}

    def operation(self, name: str) -> dict[str, Any] | None:
        with self._lock:
            item = self._operations.get(name)
            return dict(item) if item else None

    def submit(self, name: str, action: str, ngl: int | None = None) -> dict[str, Any]:
        if name not in MODELS or action not in {"start", "stop"}:
            raise ValueError(f"未知模型或操作：{name}/{action}")
        with self._lock:
            current = self._operations.get(name)
            if current and current["state"] == "running":
                return dict(current)
            op = {"name": name, "action": action, "state": "running", "message": "请求已提交，正在处理。", "started_at": time.time()}
            self._operations[name] = op
        threading.Thread(target=self._run_operation, args=(name, action, ngl), daemon=True).start()
        return dict(op)

    def _run_operation(self, name: str, action: str, ngl: int | None) -> None:
        try:
            result = self.start(name, ngl) if action == "start" else self.stop(name)
            if action == "start" and not self._wait_online(name, 300):
                raise RuntimeError("模型启动超时，请查看模型日志后重试。")
            with self._lock:
                self._operations[name].update(state="completed", message="模型已启动。" if action == "start" else "模型已停止。", result=result, finished_at=time.time())
        except Exception as exc:
            with self._lock:
                self._operations[name].update(state="error", message=str(exc), finished_at=time.time())

    def online(self, name: str, timeout: float = 1.5) -> bool:
        spec = MODELS.get(name)
        if not spec:
            return False
        try:
            http_json(f"http://127.0.0.1:{spec['port']}/health", None, timeout=timeout)
            return True
        except Exception:
            return False

    def status(self) -> list[dict[str, Any]]:
        return [
            {"name": name, "label": spec["label"], "port": spec["port"],
             "online": self.online(name)}
            for name, spec in MODELS.items()
        ]

    def _wait_online(self, name: str, timeout: float = 240) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.online(name):
                return True
            time.sleep(2)
        return False

    def set_planner_gpu(self, enabled: bool, ngl: int = 12) -> dict[str, Any]:
        """Legacy planner GPU switching helper; current deployment uses one 35B model."""
        with self._lock:
            ngl = max(1, min(int(ngl or 12), 20))
            if enabled:
                self.stop("executor")
                time.sleep(3)  # let the CUDA context release VRAM
                self.stop("planner")
                self.start("planner", ngl)
                ok = self._wait_online("planner", 150)
                if not ok:
                    self.stop("planner")
                    self._planner_gpu_ngl = 0
                    raise RuntimeError(
                        f"35B GPU（-ngl {ngl}）启动失败，可能显存不足；已停止该进程。"
                        "请降低层数（6 GB 卡建议 12）后重试。"
                    )
                self._planner_gpu_ngl = ngl
                return {"ok": True, "gpu": True, "ngl": ngl, "status": self.status()}
            self.stop("planner")
            self._planner_gpu_ngl = 0
            self.start("planner", 0)
            self._wait_online("planner", 180)
            self.start("executor")
            ok = self._wait_online("executor", 300)
            return {"ok": ok, "gpu": False, "status": self.status()}

    def start(self, name: str, ngl: int | None = None) -> dict[str, Any]:
        with self._lock:
            if name == "executor" and self._planner_gpu_ngl > 0:
                raise RuntimeError("35B GPU 模式已启用，请先恢复默认模式再启动该模型。")
            return self._start_locked(name, ngl)

    def _start_locked(self, name: str, ngl: int | None = None) -> dict[str, Any]:
        spec = MODELS.get(name)
        if not spec:
            raise ValueError(f"未知模型：{name}")
        if self.online(name):
            return {"ok": True, "already": True}
        port = int(spec["port"])
        if _port_open(port):
            raise RuntimeError(f"端口 {port} 已被其他进程占用，无法启动 {spec['label']}。")
        model = Path(spec["model"])
        if not model.exists():
            raise RuntimeError(f"模型文件不存在：{model}")
        if name == "planner" and (ngl or 0) > 0 and self.online("executor"):
            raise RuntimeError("启动 GPU 规划模型前请先停止 Qwen4 35B，避免显存不足。")
        if name == "planner":
            self._planner_gpu_ngl = int(ngl or 0)
        use_cuda = name == "executor" or (ngl or 0) > 0
        exe = CUDA_SERVER if use_cuda else Path(CPU_SERVER or "")
        if not exe or not Path(exe).exists():
            raise RuntimeError(f"找不到 llama-server：{exe}")
        args = [str(exe), "-m", str(model), "--alias", str(spec["alias"]),
                "--host", "127.0.0.1", "--port", str(port),
                "-c", str(spec["ctx"]), "-np", "1", "--jinja"]
        args += list(spec.get("extra", []))
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_path = LOG_DIR / f"{name}.out"
        flags = 0
        if hasattr(subprocess, "DETACHED_PROCESS"):
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        with open(log_path, "ab") as log:
            subprocess.Popen(
                args, cwd=str(PROJECT_ROOT), stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT,
                creationflags=flags, close_fds=True,
            )
        return {"ok": True, "started": name, "ngl": ngl or 0}

    def stop(self, name: str) -> dict[str, Any]:
        with self._lock:
            return self._stop_locked(name)

    def _stop_locked(self, name: str) -> dict[str, Any]:
        spec = MODELS.get(name)
        if not spec:
            raise ValueError(f"未知模型：{name}")
        if name == "planner":
            self._planner_gpu_ngl = 0
        port = int(spec["port"])
        pid = _pid_on_port(port)
        if pid is None:
            return {"ok": True, "already": True}
        try:
            result = subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                                    timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"停止模型进程 PID {pid} 超时。") from exc
        for _ in range(30):
            if not _port_open(port):
                return {"ok": True, "stopped": name, "pid": pid}
            time.sleep(0.2)
        detail = (result.stderr or result.stdout or "进程仍在监听端口").strip()
        if result.returncode != 0 or "Access is denied" in detail or "拒绝访问" in detail:
            helper = PROJECT_ROOT / "tools" / "stop_model_elevated.ps1"
            if not helper.is_file():
                raise RuntimeError(f"无法停止 PID {pid}：Windows 拒绝访问，提权辅助程序不存在。")
            escaped = str(helper).replace("'", "''")
            command = ("$p=Start-Process powershell.exe -Verb RunAs -Wait -PassThru "
                       f"-ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File','{escaped}','-Port','{port}','-PidToStop','{pid}'); "
                       "exit $p.ExitCode")
            try:
                elevated = subprocess.run(["powershell.exe", "-NoProfile", "-Command", command],
                                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                                          timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
            except OSError as exc:
                raise RuntimeError("无法请求 Windows 提权。") from exc
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("等待 Windows UAC 确认超时；模型仍可能运行。") from exc
            if elevated.returncode == 1223:
                raise RuntimeError("已取消 Windows UAC 提权，模型仍在运行。")
            if elevated.returncode != 0:
                raise RuntimeError(f"提权停止失败（退出码 {elevated.returncode}）。")
            for _ in range(30):
                if not _port_open(port):
                    return {"ok": True, "stopped": name, "pid": pid, "elevated": True}
                time.sleep(0.2)
            raise RuntimeError(f"提权操作结束，但 PID {pid} 仍占用端口 {port}。")
        raise RuntimeError(f"停止请求已发送，但 PID {pid} 仍占用端口 {port}。{detail}")
