"""Live runner updates pushed to the front-end over a WebSocket.

A client connects once to ``/api/v1/ws/runner`` and receives:

* an immediate snapshot of the current run;
* a full snapshot after every state change (task started, task finished,
  pause, stop request, end of batch);
* a ``keepalive`` message during long silences.

Because every message is a complete snapshot, reconnecting is enough to
recover: there is no delta to reconcile.
"""

from __future__ import annotations

import asyncio
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, WebSocket
from starlette.websockets import WebSocketDisconnect

from app.api.deps import RunnerDep
from app.core.events import Event, EventBroker, get_broker
from app.worker.runner import runner_snapshot

router = APIRouter(tags=["runs"])

KEEPALIVE_SECONDS = 25.0

BrokerDep = Annotated[EventBroker, Depends(get_broker)]


@router.websocket("/ws/runner")
async def runner_socket(
    websocket: WebSocket,
    broker: BrokerDep,
    runner: RunnerDep,
) -> None:
    """Stream the state of the current run until the client disconnects."""
    await websocket.accept()

    # Subscribe before sending so a state change happening right now is
    # queued instead of being missed.
    async with broker.subscribe() as queue:
        await websocket.send_json(
            runner_snapshot(runner.last_status, busy=runner.busy)
        )
        async with anyio.create_task_group() as task_group:
            task_group.start_soon(_forward, websocket, queue)
            # The receiver returns when the client disconnects, which then
            # cancels the sender through the task group.
            await _receive(websocket)
            task_group.cancel_scope.cancel()


async def _forward(websocket: WebSocket, queue: asyncio.Queue[Event]) -> None:
    """Send snapshots as they arrive, with a keepalive during silences."""
    while True:
        try:
            event = await asyncio.wait_for(
                queue.get(), timeout=KEEPALIVE_SECONDS
            )
        except TimeoutError:
            event = {"type": "keepalive"}
        try:
            await websocket.send_json(event)
        except (WebSocketDisconnect, RuntimeError):
            return


async def _receive(websocket: WebSocket) -> None:
    """Drain client messages to detect a disconnect promptly."""
    while True:
        try:
            message = await websocket.receive()
        except (WebSocketDisconnect, RuntimeError):
            return
        if message.get("type") == "websocket.disconnect":
            return
