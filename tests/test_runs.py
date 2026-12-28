"""Tests for the batch execution endpoint and the background worker."""

import asyncio
import random
from collections.abc import Callable
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from app.api.deps import get_runner
from app.core.config import Settings
from app.main import app
from app.models import (
    ArticleResponse,
    ArticleTask,
    BatchStatus,
    GenerationBatch,
    TaskStatus,
)
from app.worker.deepseek import DeepSeekError, LoginRequired, RunStopped
from app.worker.runner import (
    BatchAlreadyRunningError,
    BatchRunner,
    RunnerStatus,
    recover_interrupted_runs,
)

MARKER = "XXXXXXXXXXXXXXXXXXXXXXX"
PROMPT = f"Rédige un article sur {MARKER}."


class FakeRunner:
    """In-memory stand-in for the real Playwright runner."""

    def __init__(self) -> None:
        self.started: list[int] = []
        self.started_tasks: list[int | None] = []
        self.stop_requests: list[int] = []
        self.busy = False
        self.state: RunnerStatus | None = None

    def start(self, batch_id: int, *, task_id: int | None = None) -> None:
        if self.busy:
            raise BatchAlreadyRunningError
        self.started.append(batch_id)
        self.started_tasks.append(task_id)
        self.busy = True
        self.state = RunnerStatus(
            batch_id=batch_id,
            started_at=datetime.now(UTC),
        )

    @property
    def status(self) -> RunnerStatus | None:
        return self.state if self.busy else None

    def request_stop(self) -> bool:
        if not self.busy or self.state is None:
            return False
        self.stop_requests.append(self.state.batch_id)
        return True


class FakeClient:
    """Minimal DeepSeek client returning scripted answers or errors."""

    def __init__(self, outcomes: list[str | Exception]) -> None:
        self.outcomes = outcomes
        self.prompts: list[str] = []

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
        self.prompts.append(prompt)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class BlockingClient(FakeClient):
    """Client that waits for a stop request before unwinding."""

    def __init__(self) -> None:
        super().__init__([])
        self.started = asyncio.Event()

    async def generate(
        self,
        prompt: str,
        *,
        should_stop: Callable[[], bool],
    ) -> str:
        self.started.set()
        while not should_stop():
            await asyncio.sleep(0.01)
        raise RunStopped


def _add_batch(
    session: Session,
    *,
    prompt_template: str = PROMPT,
    statuses: list[TaskStatus] | None = None,
) -> GenerationBatch:
    batch = GenerationBatch(
        file_name="lot.xlsx",
        prompt_template=prompt_template,
        status=BatchStatus.PENDING,
    )
    session.add(batch)
    session.commit()
    assert batch.id is not None
    for row_index, status in enumerate(statuses or []):
        task = ArticleTask(
            generation_batch_id=batch.id,
            row_index=row_index,
            theme=f"Thème {row_index}",
            status=status,
        )
        session.add(task)
    session.commit()
    return batch


def _use_fake_runner(fake: FakeRunner) -> None:
    app.dependency_overrides[get_runner] = lambda: fake


def _batch_id(batch: GenerationBatch) -> int:
    assert batch.id is not None
    return batch.id


def _get_batch(session: Session, batch_id: int) -> GenerationBatch:
    batch = session.get(GenerationBatch, batch_id)
    assert batch is not None
    return batch


def _get_task(session: Session, task_id: int) -> ArticleTask:
    task = session.get(ArticleTask, task_id)
    assert task is not None
    return task


def _settings() -> Settings:
    return Settings(min_delay_seconds=0.0, max_delay_seconds=0.0)


def _run_to_completion(
    engine: Engine, batch_id: int, client: FakeClient
) -> BatchRunner:
    runner = BatchRunner(
        settings_factory=_settings,
        client_factory=lambda _settings: client,
        session_factory=lambda: Session(engine),
        rng=random.Random(0),
    )

    async def scenario() -> None:
        runner.start(batch_id)
        await runner.wait()

    asyncio.run(scenario())
    return runner


def test_run_batch_starts_the_worker_and_marks_it_processing(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(
        session,
        statuses=[TaskStatus.QUEUED, TaskStatus.QUEUED],
    )
    batch_id = _batch_id(batch)
    fake = FakeRunner()
    _use_fake_runner(fake)

    response = client.post(f"/api/v1/batches/{batch_id}/run")

    assert response.status_code == 202
    assert response.json() == {
        "batch_id": batch_id,
        "status": "PROCESSING",
        "queued_tasks": 2,
        "retried_errors": 0,
    }
    assert fake.started == [batch_id]
    session.expire_all()
    assert _get_batch(session, batch_id).status is BatchStatus.PROCESSING


def test_run_batch_returns_404_for_an_unknown_batch(
    client: TestClient,
) -> None:
    response = client.post("/api/v1/batches/999/run")

    assert response.status_code == 404
    assert response.json() == {"detail": "Batch not found"}


def test_run_batch_rejects_a_worker_that_is_already_busy(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.QUEUED])
    batch_id = _batch_id(batch)
    fake = FakeRunner()
    fake.busy = True
    fake.state = RunnerStatus(batch_id=42, started_at=datetime.now(UTC))
    _use_fake_runner(fake)

    response = client.post(f"/api/v1/batches/{batch_id}/run")

    assert response.status_code == 409
    assert "42" in response.json()["detail"]
    assert fake.started == []


def test_run_batch_rejects_a_batch_without_queued_tasks(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.SUCCESS])
    batch_id = _batch_id(batch)
    fake = FakeRunner()
    _use_fake_runner(fake)

    response = client.post(f"/api/v1/batches/{batch_id}/run")

    assert response.status_code == 409
    assert "No queued tasks" in response.json()["detail"]
    assert fake.started == []


def test_run_batch_mentions_retry_errors_when_only_errors_remain(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.ERROR])
    batch_id = _batch_id(batch)
    fake = FakeRunner()
    _use_fake_runner(fake)

    response = client.post(f"/api/v1/batches/{batch_id}/run")

    assert response.status_code == 409
    assert "retry_errors=true" in response.json()["detail"]
    assert fake.started == []


def test_run_batch_retries_error_tasks_on_request(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.ERROR])
    batch_id = _batch_id(batch)
    task = session.exec(select(ArticleTask)).one()
    task.error_message = "Ancienne erreur"
    session.add(task)
    session.commit()
    fake = FakeRunner()
    _use_fake_runner(fake)

    response = client.post(
        f"/api/v1/batches/{batch_id}/run", params={"retry_errors": "true"}
    )

    assert response.status_code == 202
    assert response.json()["retried_errors"] == 1
    assert response.json()["queued_tasks"] == 1
    assert fake.started == [batch_id]
    session.expire_all()
    assert task.id is not None
    refreshed = _get_task(session, task.id)
    assert refreshed.status is TaskStatus.QUEUED
    assert refreshed.error_message is None


def test_run_batch_requires_the_prompt_marker(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(
        session,
        prompt_template="Rédige un article.",
        statuses=[TaskStatus.QUEUED],
    )
    batch_id = _batch_id(batch)
    fake = FakeRunner()
    _use_fake_runner(fake)

    response = client.post(f"/api/v1/batches/{batch_id}/run")

    assert response.status_code == 422
    assert MARKER in response.json()["detail"]
    assert fake.started == []


def test_stop_batch_requests_a_stop(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.QUEUED])
    batch_id = _batch_id(batch)
    fake = FakeRunner()
    fake.busy = True
    fake.state = RunnerStatus(
        batch_id=batch_id,
        started_at=datetime.now(UTC),
    )
    _use_fake_runner(fake)

    response = client.post(f"/api/v1/batches/{batch_id}/stop")

    assert response.status_code == 202
    assert response.json() == {"batch_id": batch_id, "stopping": True}
    assert fake.stop_requests == [batch_id]


def test_stop_batch_rejects_an_idle_batch(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.QUEUED])
    batch_id = _batch_id(batch)
    _use_fake_runner(FakeRunner())

    response = client.post(f"/api/v1/batches/{batch_id}/stop")

    assert response.status_code == 409
    assert response.json() == {"detail": "This batch is not running."}


def test_runner_state_reports_the_current_run(
    client: TestClient,
) -> None:
    fake = FakeRunner()
    _use_fake_runner(fake)

    response = client.get("/api/v1/runner")
    assert response.status_code == 200
    assert response.json() == {
        "busy": False,
        "batch_id": None,
        "task_id": None,
        "started_at": None,
        "processed_tasks": 0,
    }

    fake.busy = True
    fake.state = RunnerStatus(
        batch_id=7,
        started_at=datetime.now(UTC),
        processed_tasks=3,
        task_id=12,
    )
    response = client.get("/api/v1/runner")
    assert response.status_code == 200
    assert response.json() == {
        "busy": True,
        "batch_id": 7,
        "task_id": 12,
        "started_at": "just now",
        "processed_tasks": 3,
    }


def test_worker_processes_tasks_in_order_and_stores_answers(
    engine: Engine, session: Session
) -> None:
    batch = _add_batch(
        session,
        statuses=[TaskStatus.QUEUED, TaskStatus.QUEUED],
    )
    batch_id = _batch_id(batch)
    fake = FakeClient(["Premier article", "Deuxième article"])

    runner = _run_to_completion(engine, batch_id, fake)

    assert runner.busy is False
    assert fake.prompts == [
        "Rédige un article sur Thème 0.",
        "Rédige un article sur Thème 1.",
    ]
    session.expire_all()
    tasks = session.exec(
        select(ArticleTask).order_by(col(ArticleTask.row_index))
    ).all()
    assert [task.status for task in tasks] == [
        TaskStatus.SUCCESS,
        TaskStatus.SUCCESS,
    ]
    responses = session.exec(
        select(ArticleResponse).order_by(col(ArticleResponse.article_task_id))
    ).all()
    assert [response.content for response in responses] == [
        "Premier article",
        "Deuxième article",
    ]
    refreshed = _get_batch(session, batch_id)
    assert refreshed.status is BatchStatus.COMPLETED
    assert refreshed.completed_count == 2
    assert refreshed.failed_count == 0
    assert refreshed.finished_at is not None


def test_worker_keeps_going_after_a_task_error(
    engine: Engine, session: Session
) -> None:
    batch = _add_batch(
        session,
        statuses=[TaskStatus.QUEUED, TaskStatus.QUEUED],
    )
    batch_id = _batch_id(batch)
    fake = FakeClient([DeepSeekError("Sélecteur introuvable"), "Article"])

    _run_to_completion(engine, batch_id, fake)

    session.expire_all()
    tasks = session.exec(
        select(ArticleTask).order_by(col(ArticleTask.row_index))
    ).all()
    assert tasks[0].status is TaskStatus.ERROR
    assert tasks[0].error_message == "Sélecteur introuvable"
    assert tasks[1].status is TaskStatus.SUCCESS
    refreshed = _get_batch(session, batch_id)
    assert refreshed.status is BatchStatus.COMPLETED
    assert refreshed.completed_count == 1
    assert refreshed.failed_count == 1


def test_worker_marks_the_batch_failed_when_every_task_fails(
    engine: Engine, session: Session
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.QUEUED])
    batch_id = _batch_id(batch)
    fake = FakeClient([DeepSeekError("Panne")])

    _run_to_completion(engine, batch_id, fake)

    session.expire_all()
    refreshed = _get_batch(session, batch_id)
    assert refreshed.status is BatchStatus.FAILED
    assert refreshed.completed_count == 0
    assert refreshed.failed_count == 1
    assert refreshed.finished_at is not None


def test_worker_aborts_after_three_consecutive_task_errors(
    engine: Engine, session: Session
) -> None:
    batch = _add_batch(
        session,
        statuses=[TaskStatus.QUEUED] * 4,
    )
    batch_id = _batch_id(batch)
    fake = FakeClient([DeepSeekError("Panne")] * 3)

    _run_to_completion(engine, batch_id, fake)

    session.expire_all()
    tasks = session.exec(
        select(ArticleTask).order_by(col(ArticleTask.row_index))
    ).all()
    assert [task.status for task in tasks] == [
        TaskStatus.ERROR,
        TaskStatus.ERROR,
        TaskStatus.ERROR,
        TaskStatus.QUEUED,
    ]
    refreshed = _get_batch(session, batch_id)
    assert refreshed.status is BatchStatus.FAILED
    assert refreshed.failed_count == 3


def test_worker_stops_between_tasks_and_keeps_work_resumable(
    engine: Engine, session: Session
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.QUEUED])
    batch_id = _batch_id(batch)
    blocking = BlockingClient()
    runner = BatchRunner(
        settings_factory=_settings,
        client_factory=lambda _settings: blocking,
        session_factory=lambda: Session(engine),
    )

    async def scenario() -> None:
        runner.start(batch_id)
        await blocking.started.wait()
        assert runner.request_stop() is True
        await runner.wait()

    asyncio.run(scenario())

    session.expire_all()
    task = session.exec(select(ArticleTask)).one()
    assert task.status is TaskStatus.QUEUED
    refreshed = _get_batch(session, batch_id)
    assert refreshed.status is BatchStatus.PENDING
    assert refreshed.finished_at is None


def test_worker_fails_the_batch_on_a_login_error(
    engine: Engine, session: Session
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.QUEUED])
    batch_id = _batch_id(batch)
    fake = FakeClient([LoginRequired("Session expirée")])

    _run_to_completion(engine, batch_id, fake)

    session.expire_all()
    task = session.exec(select(ArticleTask)).one()
    assert task.status is TaskStatus.QUEUED
    refreshed = _get_batch(session, batch_id)
    assert refreshed.status is BatchStatus.FAILED
    assert refreshed.finished_at is not None


def test_recover_interrupted_runs_requeues_tasks_and_batches(
    engine: Engine, session: Session
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.RUNNING])
    batch_id = _batch_id(batch)
    batch.status = BatchStatus.PROCESSING
    session.add(batch)
    session.commit()

    recover_interrupted_runs(session_factory=lambda: Session(engine))

    session.expire_all()
    task = session.exec(select(ArticleTask)).one()
    assert task.status is TaskStatus.QUEUED
    refreshed = _get_batch(session, batch_id)
    assert refreshed.status is BatchStatus.PENDING


def test_retry_task_requeues_a_failed_task_and_starts_a_targeted_run(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(
        session, statuses=[TaskStatus.ERROR, TaskStatus.SUCCESS]
    )
    batch_id = _batch_id(batch)
    failed = session.exec(
        select(ArticleTask).where(col(ArticleTask.status) == TaskStatus.ERROR)
    ).one()
    assert failed.id is not None
    failed.error_message = "Ancienne erreur"
    batch.status = BatchStatus.COMPLETED
    batch.finished_at = datetime.now(UTC)
    batch.completed_count = 1
    batch.failed_count = 1
    session.add(failed)
    session.add(batch)
    session.commit()
    fake = FakeRunner()
    _use_fake_runner(fake)

    response = client.post(
        f"/api/v1/batches/{batch_id}/tasks/{failed.id}/retry"
    )

    assert response.status_code == 202
    assert response.json() == {
        "batch_id": batch_id,
        "task_id": failed.id,
        "task_status": "QUEUED",
        "batch_status": "PROCESSING",
    }
    assert fake.started == [batch_id]
    assert fake.started_tasks == [failed.id]
    session.expire_all()
    refreshed_task = _get_task(session, failed.id)
    assert refreshed_task.status is TaskStatus.QUEUED
    assert refreshed_task.error_message is None
    refreshed_batch = _get_batch(session, batch_id)
    assert refreshed_batch.status is BatchStatus.PROCESSING
    assert refreshed_batch.finished_at is None
    assert refreshed_batch.completed_count == 1
    assert refreshed_batch.failed_count == 0


def test_retry_task_is_rejected_while_a_batch_is_running(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.ERROR])
    batch_id = _batch_id(batch)
    task = session.exec(select(ArticleTask)).one()
    assert task.id is not None
    task.error_message = "Ancienne erreur"
    session.add(task)
    session.commit()
    fake = FakeRunner()
    fake.busy = True
    fake.state = RunnerStatus(batch_id=42, started_at=datetime.now(UTC))
    _use_fake_runner(fake)

    response = client.post(f"/api/v1/batches/{batch_id}/tasks/{task.id}/retry")

    assert response.status_code == 409
    assert "42" in response.json()["detail"]
    assert fake.started == []
    session.expire_all()
    refreshed = _get_task(session, task.id)
    assert refreshed.status is TaskStatus.ERROR
    assert refreshed.error_message == "Ancienne erreur"


def test_retry_task_rejects_a_task_that_is_not_failed(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.SUCCESS])
    batch_id = _batch_id(batch)
    task = session.exec(select(ArticleTask)).one()
    assert task.id is not None
    fake = FakeRunner()
    _use_fake_runner(fake)

    response = client.post(f"/api/v1/batches/{batch_id}/tasks/{task.id}/retry")

    assert response.status_code == 409
    assert response.json() == {"detail": "Only failed tasks can be retried."}
    assert fake.started == []


def test_retry_task_returns_404_for_unknown_batch_or_task(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.ERROR])
    batch_id = _batch_id(batch)
    task = session.exec(select(ArticleTask)).one()
    assert task.id is not None
    _use_fake_runner(FakeRunner())

    response = client.post(f"/api/v1/batches/999/tasks/{task.id}/retry")
    assert response.status_code == 404
    assert response.json() == {"detail": "Batch not found"}

    response = client.post(f"/api/v1/batches/{batch_id}/tasks/999/retry")
    assert response.status_code == 404
    assert response.json() == {"detail": "Task not found"}


def test_worker_runs_only_the_targeted_retry(
    engine: Engine, session: Session
) -> None:
    batch = _add_batch(session, statuses=[TaskStatus.ERROR, TaskStatus.QUEUED])
    batch_id = _batch_id(batch)
    failed = session.exec(
        select(ArticleTask).where(col(ArticleTask.status) == TaskStatus.ERROR)
    ).one()
    assert failed.id is not None
    failed.status = TaskStatus.QUEUED
    failed.error_message = "Ancienne erreur"
    session.add(failed)
    session.commit()
    fake = FakeClient(["Article relancé"])
    runner = BatchRunner(
        settings_factory=_settings,
        client_factory=lambda _settings: fake,
        session_factory=lambda: Session(engine),
    )

    async def scenario() -> None:
        runner.start(batch_id, task_id=failed.id)
        await runner.wait()

    asyncio.run(scenario())

    assert fake.prompts == ["Rédige un article sur Thème 0."]
    session.expire_all()
    refreshed_task = _get_task(session, failed.id)
    assert refreshed_task.status is TaskStatus.SUCCESS
    assert refreshed_task.error_message is None
    queued = session.exec(
        select(ArticleTask).where(col(ArticleTask.status) == TaskStatus.QUEUED)
    ).one()
    assert queued.row_index == 1
    article = session.exec(select(ArticleResponse)).one()
    assert article.content == "Article relancé"
    refreshed_batch = _get_batch(session, batch_id)
    assert refreshed_batch.status is BatchStatus.PENDING
    assert refreshed_batch.completed_count == 1
    assert refreshed_batch.failed_count == 0
