# -*- coding: utf-8 -*-
"""WebSocket fan-out for task events.

The agent runs in a worker thread, so events are published with
``loop.call_soon_threadsafe``. A slow browser can only lose its own events:
the queue keeps the newest ones and never blocks the agent.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

MAX_QUEUE = 5_000


class EventHub:
    def __init__(self) -> None:
        self._clients: set[asyncio.Queue[dict[str, Any]]] = set()

    @property
    def client_count(self) -> int:
        return len(self._clients)

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=MAX_QUEUE)
        self._clients.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._clients.discard(queue)

    def publish(self, event: dict[str, Any]) -> None:
        """Must be called from the event loop thread."""
        for queue in list(self._clients):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    queue.put_nowait(event)
                except asyncio.QueueFull:
                    pass

    def publish_snapshot(self, data: dict[str, Any]) -> None:
        self.publish({"type": "snapshot", "ts": time.time(), "data": data})


def encode_event(event: dict[str, Any]) -> str:
    """JSON text for a single event (kept for logging/tests)."""
    return json.dumps(event, ensure_ascii=False, separators=(",", ":"))
