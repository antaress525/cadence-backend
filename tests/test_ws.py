"""Tests for live runner updates over the WebSocket."""

import asyncio
import random
from collections.abc import Callable
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.api.deps import get_runner
from app.core.config import Settings
from app.core.events import Event, EventBroker, broker
from app.main import app
from app.models import ArticleTask, BatchStatus, GenerationBatch, TaskStatus
from app.worker.runner import BatchRunner, RunnerStatus, runner_snapshot

MARKER = "XXXXXXXXXXXXXXXXXXXXXXX"
PROMPT = f"Rédige un article sur {MARKER}."


class FakeRunner:
    """Stand-in exposing only what the WebSocket endpoint reads."""

    def __init__(self) -> None:
        self.busy = False
        self.state: RunnerStatus | None = None

    @property
    def last_status(self) -> RunnerStatus | None:
        return self.state


class RecordingBroker(EventBroker):
    """Broker keeping every published snapshot for assertions."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[Event] = []

    def publish(self, event: Event) -> None:
        self.events.append(event)


class FakeClient:
    def __init__(self, contents: list[str]) -> None:
        self.contents = contents

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(
        self,
        _exc_type: object,
        _exc: object,
        _traceback: object,
    ) -> None:
        return None

    async def generate(
        self,
        prompt: str,
        *,
        should_stop: Callable[[], bool],
    ) -> str:
        return self.contents.pop(0)


def _settings(min_delay: float = 0.0, max_delay: float = 0.0) -> Settings:
    return Settings(min_delay_seconds=min_delay, max_delay_seconds=max_delay)


def _add_batch(session: Session, task_count: int = 2) -> GenerationBatch:
    batch = GenerationBatch(
        file_name="lot.xlsx",
        prompt_template=PROMPT,
        total_rows=task_count,
    )
    session.add(batch)
    session.commit()
    assert batch.id is not None
    for row_index in range(task_count):
        session.add(
            ArticleTask(
                generation_batch_id=batch.id,
                row_index=row_index,
                theme=f"Thème {row_index}",
                status=TaskStatus.QUEUED,
            )
        )
    session.commit()
    return batch


def _run_batch(
    engine: Engine,
    batch_id: int,
    client: FakeClient,
    broker: RecordingBroker,
    *,
    settings: Settings | None = None,
) -> None:
    runner = BatchRunner(
        settings_factory=lambda: settings or _settings(),
        client_factory=lambda _settings: client,
        session_factory=lambda: Session(engine),
        rng=random.Random(0),
        broker=broker,
    )

    async def scenario() -> None:
        runner.start(batch_id)
        await runner.wait()

    asyncio.run(scenario())


def test_snapshot_is_complete_when_idle() -> None:
    assert runner_snapshot(None, busy=False) == {
        "type": "runner_state",
        "busy": False,
    }


def test_snapshot_describes_the_current_task() -> None:
    started_at = datetime(2026, 12, 6, 10, tzinfo=UTC)
    status = RunnerStatus(
        batch_id=3,
        started_at=started_at,
        phase="generating",
        processed_tasks=5,
        total_tasks=10,
        completed_tasks=4,
        failed_tasks=1,
        task_id=7,
        task_theme="Sujet",
        task_row_index=5,
        batch_status=BatchStatus.PROCESSING,
    )

    payload = runner_snapshot(status, busy=True)

    assert payload["busy"] is True
    assert payload["batch_id"] == 3
    assert payload["batch_status"] == "PROCESSING"
    assert payload["phase"] == "generating"
    assert payload["started_at"] == started_at.isoformat()
    assert payload["total_tasks"] == 10
    assert payload["completed_tasks"] == 4
    assert payload["failed_tasks"] == 1
    assert payload["current_task"] == {
        "id": 7,
        "row_index": 5,
        "theme": "Sujet",
    }


def test_broker_keeps_only_the_latest_snapshot() -> None:
    async def scenario() -> Event:
        local = EventBroker()
        async with local.subscribe() as queue:
            local.publish({"type": "runner_state", "busy": True})
            local.publish({"type": "runner_state", "busy": False})
            return await asyncio.wait_for(queue.get(), timeout=1)

    assert asyncio.run(scenario()) == {
        "type": "runner_state",
        "busy": False,
    }


def test_socket_sends_the_current_state_on_connection(
    client: TestClient,
) -> None:
    app.dependency_overrides[get_runner] = lambda: FakeRunner()

    with client.websocket_connect("/api/v1/ws/runner") as websocket:
        assert websocket.receive_json() == {
            "type": "runner_state",
            "busy": False,
        }


def test_socket_replays_the_last_finished_run(client: TestClient) -> None:
    fake = FakeRunner()
    fake.state = RunnerStatus(
        batch_id=9,
        started_at=datetime(2026, 12, 6, tzinfo=UTC),
        phase="finished",
        total_tasks=4,
        completed_tasks=4,
        batch_status=BatchStatus.COMPLETED,
    )
    app.dependency_overrides[get_runner] = lambda: fake

    with client.websocket_connect("/api/v1/ws/runner") as websocket:
        payload = websocket.receive_json()

    assert payload["busy"] is False
    assert payload["batch_id"] == 9
    assert payload["phase"] == "finished"
    assert payload["batch_status"] == "COMPLETED"
    assert payload["total_tasks"] == 4


def test_socket_streams_published_snapshots(client: TestClient) -> None:
    fake = FakeRunner()
    app.dependency_overrides[get_runner] = lambda: fake

    with client.websocket_connect("/api/v1/ws/runner") as websocket:
        websocket.receive_json()
        fake.busy = True
        fake.state = RunnerStatus(
            batch_id=5,
            started_at=datetime(2026, 12, 6, tzinfo=UTC),
            phase="generating",
            total_tasks=10,
            completed_tasks=2,
            task_id=7,
            task_theme="Sujet",
            task_row_index=2,
            batch_status=BatchStatus.PROCESSING,
        )
        broker.publish(runner_snapshot(fake.state, busy=True))

        payload = websocket.receive_json()

    assert payload["busy"] is True
    assert payload["batch_id"] == 5
    assert payload["phase"] == "generating"
    assert payload["total_tasks"] == 10
    assert payload["current_task"] == {
        "id": 7,
        "row_index": 2,
        "theme": "Sujet",
    }


def test_runner_publishes_every_lifecycle_step(
    engine: Engine, session: Session
) -> None:
    batch = _add_batch(session, task_count=2)
    assert batch.id is not None
    recording = RecordingBroker()

    _run_batch(
        engine, batch.id, FakeClient(["Article 1", "Article 2"]), recording
    )

    assert recording.events[0]["busy"] is True
    assert recording.events[0]["phase"] == "starting"

    generating = [
        event for event in recording.events if event["phase"] == "generating"
    ]
    assert [event["current_task"]["theme"] for event in generating] == [
        "Thème 0",
        "Thème 1",
    ]
    assert [event["current_task"]["row_index"] for event in generating] == [
        0,
        1,
    ]

    final = recording.events[-1]
    assert final["busy"] is False
    assert final["phase"] == "finished"
    assert final["batch_status"] == "COMPLETED"
    assert final["current_task"] is None
    assert final["total_tasks"] == 2
    assert final["completed_tasks"] == 2
    assert final["failed_tasks"] == 0


def test_runner_announces_the_random_pause(
    engine: Engine, session: Session
) -> None:
    batch = _add_batch(session, task_count=2)
    assert batch.id is not None
    recording = RecordingBroker()

    _run_batch(
        engine,
        batch.id,
        FakeClient(["Article 1", "Article 2"]),
        recording,
        settings=_settings(0.01, 0.01),
    )

    waiting = [
        event for event in recording.events if event["phase"] == "waiting"
    ]
    assert len(waiting) == 1
    assert waiting[0]["pause_until"] is not None
    assert waiting[0]["current_task"] is None
