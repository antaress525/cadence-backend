"""In-process event bus for live runner updates.

The application runs a single background worker, so a small in-memory
broadcaster is enough: the runner publishes a full snapshot whenever its state
changes, and every connected WebSocket client receives the latest one.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

Event = dict[str, Any]


class EventBroker:
    """Broadcast runner snapshots to connected WebSocket clients.

    Every published event is a complete snapshot, so a subscriber queue only
    keeps the latest one. A slow client can never make memory grow: it skips
    intermediate states instead, which is harmless because the next message
    carries the whole state again.
    """

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[Event]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def publish(self, event: Event) -> None:
        """Publish a snapshot from any thread.

        Called from the worker task as well as from request handlers, so the
        dispatch is scheduled on the loop that owns the subscriber queues.
        """
        if not self._subscribers:
            return
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(self._dispatch, event)

    def _dispatch(self, event: Event) -> None:
        """Push an event to every queue; runs on the subscriber loop."""
        for queue in self._subscribers:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # Replace the stale snapshot with the freshest one.
                queue.get_nowait()
                queue.put_nowait(event)

    @asynccontextmanager
    async def subscribe(self) -> AsyncGenerator[asyncio.Queue[Event], None]:
        """Yield a queue receiving the latest snapshot on each change."""
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=1)
        # The loop is recorded on subscription: publishing before any client
        # connects needs no scheduling at all, since snapshots are rebuilt
        # from the runner state when a client arrives.
        self._loop = asyncio.get_running_loop()
        self._subscribers.add(queue)
        try:
            yield queue
        finally:
            self._subscribers.discard(queue)


broker = EventBroker()


def get_broker() -> EventBroker:
    """FastAPI dependency returning the application-wide broker."""
    return broker
