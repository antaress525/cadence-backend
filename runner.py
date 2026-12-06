"""Background worker that generates a batch's articles through DeepSeek."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Protocol, cast

from sqlalchemy import func
from sqlmodel import Session, col, select

from deepseek import DeepSeekClient, DeepSeekError, LoginRequired, RunStopped
from models import (
    ArticleResponse,
    ArticleTask,
    BatchStatus,
    GenerationBatch,
    TaskStatus,
)
from settings import Settings

logger = logging.getLogger(__name__)

PROMPT_MARKER = "XXXXXXXXXXXXXXXXXXXXXXX"
MAX_ERROR_LENGTH = 1000
MAX_CONSECUTIVE_ERRORS = 3


class DeepSeekClientProtocol(Protocol):
    """What the runner needs from a browser client."""

    async def __aenter__(self) -> "DeepSeekClientProtocol": ...

    async def __aexit__(
        self,
        _exc_type: object,
        _exc: object,
        _traceback: object,
    ) -> None: ...

    async def generate(
        self,
        prompt: str,
        *,
        should_stop: Callable[[], bool],
    ) -> str: ...


class BatchAlreadyRunningError(RuntimeError):
    """Another batch is already using the browser."""


def _default_client(settings: Settings) -> DeepSeekClientProtocol:
    return DeepSeekClient(settings)


@dataclass(frozen=True)
class TaskWork:
    id: int
    prompt: str


@dataclass(frozen=True)
class RunnerStatus:
    batch_id: int
    started_at: datetime
    processed_tasks: int = 0
    task_id: int | None = None


class BatchRunner:
    """Run one batch at a time in the background, resuming from the database."""

    def __init__(
        self,
        *,
        settings_factory: Callable[[], Settings] = Settings.from_env,
        client_factory: Callable[
            [Settings], DeepSeekClientProtocol
        ] = _default_client,
        session_factory: Callable[[], Session] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._settings_factory = settings_factory
        self._client_factory = client_factory
        self._session_factory = session_factory or _open_session
        self._rng = rng or random.Random()
        self._runner_task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None
        self._status: RunnerStatus | None = None

    @property
    def busy(self) -> bool:
        """Whether a batch is currently being processed."""
        return self._runner_task is not None and not self._runner_task.done()

    @property
    def status(self) -> RunnerStatus | None:
        """Live state of the current run, if any."""
        return self._status if self.busy else None

    def start(self, batch_id: int, *, task_id: int | None = None) -> None:
        """Start processing a batch, or a single task, in the current loop."""
        if self.busy:
            raise BatchAlreadyRunningError
        settings = self._settings_factory()
        self._stop_event = asyncio.Event()
        self._status = RunnerStatus(
            batch_id=batch_id,
            started_at=datetime.now(UTC),
        )
        name = f"cadence-batch-{batch_id}"
        if task_id is not None:
            name += f"-task-{task_id}"
        self._runner_task = asyncio.create_task(
            self._run(batch_id, settings, task_id=task_id),
            name=name,
        )

    def request_stop(self) -> bool:
        """Ask the current run to stop at the next safe point."""
        if not self.busy or self._stop_event is None:
            return False
        self._stop_event.set()
        return True

    async def wait(self) -> None:
        """Wait for the current run to finish."""
        task = self._runner_task
        if task is None:
            return
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def shutdown(self) -> None:
        """Cancel the current run, used when the application stops."""
        task = self._runner_task
        if task is None or task.done():
            return
        if self._stop_event is not None:
            self._stop_event.set()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _run(
        self,
        batch_id: int,
        settings: Settings,
        *,
        task_id: int | None = None,
    ) -> None:
        fatal_error: str | None = None
        consecutive_errors = 0
        try:
            client = self._client_factory(settings)
            async with client:
                while not self._should_stop():
                    work = self._claim_next_task(batch_id, task_id=task_id)
                    if work is None:
                        break
                    self._update_status(task_id=work.id)
                    logger.info(
                        "Batch %s: génération de la tâche %s.",
                        batch_id,
                        work.id,
                    )
                    task_failed = False
                    try:
                        content = await client.generate(
                            work.prompt,
                            should_stop=self._should_stop,
                        )
                    except RunStopped:
                        self._requeue_task(work.id)
                        logger.info(
                            "Batch %s: arrêt demandé, tâche %s remise en "
                            "attente.",
                            batch_id,
                            work.id,
                        )
                        break
                    except LoginRequired:
                        raise
                    except Exception as exc:
                        task_failed = True
                        self._fail_task(work.id, exc)
                        logger.exception(
                            "Batch %s: échec de la tâche %s.",
                            batch_id,
                            work.id,
                        )
                    else:
                        consecutive_errors = 0
                        self._save_success(work.id, content)
                        logger.info(
                            "Batch %s: tâche %s terminée (%s caractères).",
                            batch_id,
                            work.id,
                            len(content),
                        )

                    if self._status is not None:
                        self._status = replace(
                            self._status,
                            processed_tasks=self._status.processed_tasks + 1,
                        )

                    if task_failed:
                        consecutive_errors += 1
                        if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                            raise DeepSeekError(
                                f"{consecutive_errors} échecs consécutifs ; "
                                "arrêt du lot pour éviter une boucle "
                                "d'erreurs."
                            )

                    self._refresh_batch_counts(batch_id)
                    if task_id is not None:
                        # A targeted retry must not pick up the batch's other
                        # queued tasks.
                        break
                    if self._should_stop():
                        break
                    if not self._has_queued_tasks(batch_id):
                        break
                    await self._pause(settings)
        except LoginRequired as exc:
            fatal_error = str(exc)
            logger.error("Batch %s: %s", batch_id, exc)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            fatal_error = f"Erreur inattendue du navigateur : {exc}"
            logger.exception(
                "Batch %s interrompu par une erreur inattendue.", batch_id
            )
        finally:
            self._requeue_running_tasks(batch_id)
            try:
                self._finalize_batch(batch_id, fatal_error=fatal_error)
            except Exception:
                logger.exception(
                    "Impossible de finaliser l'état du batch %s.", batch_id
                )
            self._status = None
            self._runner_task = None

    def _should_stop(self) -> bool:
        return self._stop_event is not None and self._stop_event.is_set()

    def _update_status(self, **changes: object) -> None:
        if self._status is not None:
            self._status = replace(self._status, **changes)

    async def _pause(self, settings: Settings) -> None:
        delay = self._rng.uniform(
            settings.min_delay_seconds, settings.max_delay_seconds
        )
        if delay <= 0:
            return
        logger.info(
            "Pause aléatoire de %.0f s avant la tâche suivante.", delay
        )
        loop = asyncio.get_running_loop()
        deadline = loop.time() + delay
        while not self._should_stop():
            remaining = deadline - loop.time()
            if remaining <= 0:
                return
            await asyncio.sleep(min(1.0, remaining))

    def _claim_next_task(
        self, batch_id: int, *, task_id: int | None = None
    ) -> TaskWork | None:
        with self._session_factory() as session:
            batch = session.get(GenerationBatch, batch_id)
            if batch is None:
                return None
            statement = select(ArticleTask).where(
                col(ArticleTask.generation_batch_id) == batch_id,
                col(ArticleTask.status) == TaskStatus.QUEUED,
            )
            if task_id is not None:
                statement = statement.where(col(ArticleTask.id) == task_id)
            task = session.exec(
                statement.order_by(
                    col(ArticleTask.row_index), col(ArticleTask.id)
                )
            ).first()
            if task is None or task.id is None:
                return None
            task.status = TaskStatus.RUNNING
            task.error_message = None
            session.add(task)
            session.commit()
            prompt = batch.prompt_template.replace(PROMPT_MARKER, task.theme)
            return TaskWork(id=task.id, prompt=prompt)

    def _save_success(self, task_id: int, content: str) -> None:
        with self._session_factory() as session:
            task = session.get(ArticleTask, task_id)
            if task is None:
                return
            task.status = TaskStatus.SUCCESS
            task.error_message = None
            session.add(task)
            response = session.exec(
                select(ArticleResponse).where(
                    col(ArticleResponse.article_task_id) == task_id
                )
            ).first()
            if response is None:
                session.add(
                    ArticleResponse(
                        article_task_id=task_id,
                        content=content,
                    )
                )
            else:
                response.content = content
                session.add(response)
            session.commit()

    def _fail_task(self, task_id: int, exc: Exception) -> None:
        message = str(exc).strip() or type(exc).__name__
        with self._session_factory() as session:
            task = session.get(ArticleTask, task_id)
            if task is None:
                return
            task.status = TaskStatus.ERROR
            task.error_message = message[:MAX_ERROR_LENGTH]
            session.add(task)
            session.commit()

    def _requeue_task(self, task_id: int) -> None:
        with self._session_factory() as session:
            task = session.get(ArticleTask, task_id)
            if task is None or task.status is not TaskStatus.RUNNING:
                return
            task.status = TaskStatus.QUEUED
            session.add(task)
            session.commit()

    def _requeue_running_tasks(self, batch_id: int) -> None:
        """Return tasks interrupted by a crash or a stop to the queue."""
        with self._session_factory() as session:
            tasks = session.exec(
                select(ArticleTask).where(
                    col(ArticleTask.generation_batch_id) == batch_id,
                    col(ArticleTask.status) == TaskStatus.RUNNING,
                )
            ).all()
            for task in tasks:
                task.status = TaskStatus.QUEUED
                session.add(task)
            if tasks:
                session.commit()

    def _refresh_batch_counts(self, batch_id: int) -> None:
        with self._session_factory() as session:
            batch = session.get(GenerationBatch, batch_id)
            if batch is None:
                return
            counts = task_counts(session, batch_id)
            batch.completed_count = counts.get(TaskStatus.SUCCESS, 0)
            batch.failed_count = counts.get(TaskStatus.ERROR, 0)
            session.add(batch)
            session.commit()

    def _has_queued_tasks(self, batch_id: int) -> bool:
        with self._session_factory() as session:
            count = session.exec(
                select(func.count())
                .select_from(ArticleTask)
                .where(
                    col(ArticleTask.generation_batch_id) == batch_id,
                    col(ArticleTask.status) == TaskStatus.QUEUED,
                )
            ).one()
            return count > 0

    def _finalize_batch(
        self, batch_id: int, *, fatal_error: str | None
    ) -> None:
        with self._session_factory() as session:
            batch = session.get(GenerationBatch, batch_id)
            if batch is None:
                return
            counts = task_counts(session, batch_id)
            batch.completed_count = counts.get(TaskStatus.SUCCESS, 0)
            batch.failed_count = counts.get(TaskStatus.ERROR, 0)
            remaining = counts.get(TaskStatus.QUEUED, 0) + counts.get(
                TaskStatus.RUNNING, 0
            )

            if fatal_error:
                logger.error(
                    "Batch %s: arrêt sur erreur fatale (%s).",
                    batch_id,
                    fatal_error,
                )
                batch.status = BatchStatus.FAILED
                batch.finished_at = datetime.now(UTC)
            elif remaining:
                batch.status = BatchStatus.PENDING
                batch.finished_at = None
            elif batch.completed_count:
                batch.status = BatchStatus.COMPLETED
                batch.finished_at = datetime.now(UTC)
            else:
                batch.status = BatchStatus.FAILED
                batch.finished_at = datetime.now(UTC)
            session.add(batch)
            session.commit()


def _open_session() -> Session:
    # Imported lazily so tests can monkeypatch database.SessionLocal.
    from database import SessionLocal

    return SessionLocal()


def task_counts(session: Session, batch_id: int) -> dict[TaskStatus, int]:
    """Count a batch's tasks by status."""
    rows = session.exec(
        select(ArticleTask.status, func.count())
        .where(col(ArticleTask.generation_batch_id) == batch_id)
        .group_by(ArticleTask.status)
    ).all()
    return {cast(TaskStatus, status): count for status, count in rows}


def recover_interrupted_runs(
    session_factory: Callable[[], Session] | None = None,
) -> None:
    """Requeue tasks left RUNNING by a previous process.

    Called once at startup: an application restart cannot preserve the
    browser session, so unfinished work must become resumable again.
    """
    factory = session_factory or _open_session
    with factory() as session:
        tasks = session.exec(
            select(ArticleTask).where(
                col(ArticleTask.status) == TaskStatus.RUNNING
            )
        ).all()
        for task in tasks:
            task.status = TaskStatus.QUEUED
            session.add(task)

        batches = session.exec(
            select(GenerationBatch).where(
                col(GenerationBatch.status) == BatchStatus.PROCESSING
            )
        ).all()
        for batch in batches:
            assert batch.id is not None
            counts = task_counts(session, batch.id)
            batch.completed_count = counts.get(TaskStatus.SUCCESS, 0)
            batch.failed_count = counts.get(TaskStatus.ERROR, 0)
            remaining = counts.get(TaskStatus.QUEUED, 0) + counts.get(
                TaskStatus.RUNNING, 0
            )
            if remaining:
                batch.status = BatchStatus.PENDING
                batch.finished_at = None
            elif batch.completed_count:
                batch.status = BatchStatus.COMPLETED
                batch.finished_at = datetime.now(UTC)
            else:
                batch.status = BatchStatus.FAILED
                batch.finished_at = datetime.now(UTC)
            session.add(batch)

        if tasks or batches:
            session.commit()
            logger.info(
                "Reprise : %s tâche(s) et %s lot(s) interrompus remis en "
                "attente.",
                len(tasks),
                len(batches),
            )


runner = BatchRunner()
