from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any


class EventBus:
    """In-process pub/sub for SSE workflow events."""

    def __init__(self) -> None:
        self._queues: dict[str, list[asyncio.Queue]] = defaultdict(list)
        self._history: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._lock = asyncio.Lock()

    async def publish(self, run_id: str, event: dict[str, Any]) -> None:
        async with self._lock:
            self._history[run_id].append(event)
            queues = list(self._queues.get(run_id, []))
        for q in queues:
            await q.put(event)

    async def subscribe(self, run_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        async with self._lock:
            self._queues[run_id].append(q)
            for item in self._history.get(run_id, []):
                await q.put(item)
        return q

    async def unsubscribe(self, run_id: str, q: asyncio.Queue) -> None:
        async with self._lock:
            if run_id in self._queues and q in self._queues[run_id]:
                self._queues[run_id].remove(q)

    def history(self, run_id: str) -> list[dict[str, Any]]:
        return list(self._history.get(run_id, []))


event_bus = EventBus()
