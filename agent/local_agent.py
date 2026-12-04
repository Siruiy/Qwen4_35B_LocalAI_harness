# -*- coding: utf-8 -*-
"""Standalone local coding agent for llama.cpp Chat Completions APIs.

CLI entry point. The planner/executor workflow, tool schema, path rules and
approval flow live in ``agent/core.py`` so the Web UI (``agent/web``) reuses
exactly the same implementation instead of duplicating it.

No Codex dependency and no third-party Python packages. The 35B model is
invoked explicitly by /deep or /planner; the 9B model is the normal executor.
File writes and shell commands require interactive approval.
"""

from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path
from typing import Any

try:  # imported as a module: ``python -m agent.local_agent``
    from agent.core import (
        DEFAULT_FAST_MODEL,
        DEFAULT_FAST_URL,
        DEFAULT_PLANNER_MODEL,
        DEFAULT_PLANNER_URL,
        AgentCore,
        ApprovalRequest,
    )
except ImportError:  # run as a script: ``python C:\LocalAI\agent\local_agent.py``
    from core import (  # type: ignore[no-redef]
        DEFAULT_FAST_MODEL,
        DEFAULT_FAST_URL,
        DEFAULT_PLANNER_MODEL,
        DEFAULT_PLANNER_URL,
        AgentCore,
        ApprovalRequest,
    )


def ask(question: str) -> bool:
    try:
        answer = input(f"\n{question} [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in {"y", "yes"}


class ConsoleApprovals:
    """Interactive terminal approval: prints the proposed action, asks y/N."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def decide(self, request: ApprovalRequest) -> bool:
        with self._lock:
            if request.kind == "write":
                print("\n=== Proposed file change ===")
                print(f"Path: {request.path} | {request.action}")
                if request.diff:
                    lines = request.diff.splitlines()
                    shown = lines[:100]
                    print("\n".join(shown))
                    if len(lines) > len(shown):
                        print(f"... diff shortened ({len(lines)} lines total) ...")
                return ask("Approve this file write?")
            if request.kind == "command":
                print("\n=== Proposed command ===")
                print(f"Working directory: {request.cwd}")
                print(request.command)
                return ask("Run this command? Commands execute with your Windows user permissions")
        return False


class ConsoleSink:
    """Prints agent events with the same wording the CLI used before."""

    def __init__(self) -> None:
        self._text_open = False

    def __call__(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "planner_started":
            print("\nQwen 35B Planner:\n", end="", flush=True)
            self._text_open = True
        elif kind == "triage_decided":
            if not event.get("needs_planning"):
                print(f"\n[跳过 35B 规划] {event.get('reason', '')}；直接交给 9B。")
        elif kind == "planner_delta":
            sys.stdout.write(event.get("text", ""))
            sys.stdout.flush()
        elif kind == "planner_completed":
            if self._text_open:
                print("\n")
                self._text_open = False
        elif kind == "agent_delta":
            if not self._text_open:
                print("\nQwen 9B:\n", end="", flush=True)
                self._text_open = True
            sys.stdout.write(event.get("text", ""))
            sys.stdout.flush()
        elif kind == "tool_call":
            if self._text_open:
                print("\n")
                self._text_open = False
            print(f"\n[Tool call] {event.get('name', '')}", flush=True)
        elif kind == "agent_message":
            text = event.get("text") or ""
            warning = event.get("warning")
            if warning:
                print(f"\n{warning}\n")
            elif not text:
                print("\nQwen 9B returned an empty response. This can indicate that tool calling or the chat template is incompatible.\n")
            elif self._text_open:
                print("\n")
            self._text_open = False
        elif kind == "command_output":
            if event.get("timed_out"):
                print(f"\n[command timed out] {event.get('command', '')[:200]}")
            else:
                print(f"\n[command exit code {event.get('exit_code')}]")


def print_health(agent: AgentCore) -> None:
    print("Checking local model servers...")
    for entry in agent.check_models():
        if entry.get("online"):
            print(f"  {entry['label']}: reachable ({entry['detail'][:200]})")
        else:
            print(f"  {entry['label']}: unavailable ({entry['detail']})")


def main() -> int:
    parser = argparse.ArgumentParser(description="Local 9B executor + 35B planner; no Codex required.")
    parser.add_argument("--workspace", default=r"C:\LocalAI", help="Project directory the agent is allowed to access")
    parser.add_argument("--fast-url", default=DEFAULT_FAST_URL, help="9B Chat Completions endpoint")
    parser.add_argument("--planner-url", default=DEFAULT_PLANNER_URL, help="35B Chat Completions endpoint")
    parser.add_argument("--fast-model", default=DEFAULT_FAST_MODEL, help="9B model alias")
    parser.add_argument("--planner-model", default=DEFAULT_PLANNER_MODEL, help="35B model alias")
    parser.add_argument("--no-stream", action="store_true", help="Disable token streaming (use non-streaming responses)")
    args = parser.parse_args()

    root = Path(args.workspace).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    agent = AgentCore(
        root,
        fast_url=args.fast_url,
        planner_url=args.planner_url,
        fast_model=args.fast_model,
        planner_model=args.planner_model,
        approvals=ConsoleApprovals(),
        event_sink=ConsoleSink(),
        stream=not args.no_stream,
    )

    print("Local Hybrid Coding Agent")
    print(f"Workspace : {root}")
    print(f"Executor  : {args.fast_model} -> {args.fast_url}")
    print(f"Planner   : {args.planner_model} -> {args.planner_url}")
    print("Commands: /deep <task> (35B plans, then 9B executes), /planner <task> (35B only),")
    print("          /fast <task> (9B only), /health, /reset, /help, /quit")
    print("File writes and shell commands always require your approval.\n")
    print_health(agent)

    while True:
        try:
            line = input("\nYou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            return 0
        if not line:
            continue
        if line in {"/quit", "/exit"}:
            print("Bye.")
            return 0
        if line == "/help":
            print("/deep <task>    Ask 35B to plan, then give that plan to 9B for implementation.")
            print("/planner <task> Ask 35B only; no file tools or changes.")
            print("/fast <task>    Use 9B only.")
            print("/health         Check both llama-server health endpoints.")
            print("/reset          Clear 9B conversation history.")
            print("/quit           Exit.")
            continue
        if line == "/health":
            print_health(agent)
            continue
        if line == "/reset":
            agent.history.clear()
            print("9B conversation history cleared.")
            continue
        if line.startswith("/planner "):
            task = line[len("/planner "):].strip()
            if not task:
                print("Usage: /planner <task>")
                continue
            try:
                agent.planner(task)
            except Exception as exc:
                print(f"\nPlanner error: {exc}\n")
            continue
        if line.startswith("/deep "):
            task = line[len("/deep "):].strip()
            if not task:
                print("Usage: /deep <task>")
                continue
            try:
                agent.run_deep(task)
            except Exception as exc:
                print(f"\nDeep task failed: {type(exc).__name__}: {exc}\n")
            continue
        if line.startswith("/fast "):
            task = line[len("/fast "):].strip()
            if not task:
                print("Usage: /fast <task>")
                continue
            try:
                agent.ask_executor(task)
            except Exception as exc:
                print(f"\nExecutor error: {type(exc).__name__}: {exc}\n")
            continue
        try:
            agent.ask_executor(line)
        except Exception as exc:
            print(f"\nExecutor error: {type(exc).__name__}: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
