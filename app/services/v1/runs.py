"""Batch execution business logic (API v1)."""

import logging

from sqlmodel import Session, col, select

from app.core.constants import PROMPT_MARKER
from app.models import ArticleTask, BatchStatus, GenerationBatch, TaskStatus
from app.schemas.v1.runs import RunnerState, RunResponse, StopResponse
from app.services.v1.errors import (
    BatchNotFoundError,
    ConflictError,
    InternalError,
    UnprocessableError,
)
from app.worker.runner import (
    BatchAlreadyRunningError,
    BatchRunner,
    task_counts,
)

logger = logging.getLogger(__name__)


def start_batch(
    session: Session,
    runner: BatchRunner,
    batch_id: int,
    *,
    retry_errors: bool = False,
) -> RunResponse:
    """Start generating the batch's queued tasks in the background."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise BatchNotFoundError()

    if runner.busy:
        state = runner.status
        current = state.batch_id if state else None
        raise ConflictError(
            f"Batch {current} is already running. "
            "Only one batch can run at a time."
        )

    if PROMPT_MARKER not in batch.prompt_template:
        raise UnprocessableError(
            "The prompt template does not contain the marker "
            f"{PROMPT_MARKER}. Add it where the theme should be inserted."
        )

    counts = task_counts(session, batch_id)
    queued = counts.get(TaskStatus.QUEUED, 0)
    errors = counts.get(TaskStatus.ERROR, 0)
    retried = 0

    if retry_errors and errors:
        error_tasks = session.exec(
            select(ArticleTask).where(
                col(ArticleTask.generation_batch_id) == batch_id,
                col(ArticleTask.status) == TaskStatus.ERROR,
            )
        ).all()
        for task in error_tasks:
            task.status = TaskStatus.QUEUED
            task.error_message = None
            session.add(task)
        retried = len(error_tasks)
        queued += retried
        errors -= retried

    if queued == 0:
        detail = "No queued tasks for this batch."
        if errors and not retry_errors:
            detail += (
                " Failed tasks are not requeued: use retry_errors=true "
                "to put them back in the queue."
            )
        raise ConflictError(detail)

    batch.status = BatchStatus.PROCESSING
    batch.finished_at = None
    session.add(batch)
    session.flush()

    counts = task_counts(session, batch_id)
    batch.failed_count = counts.get(TaskStatus.ERROR, 0)
    session.add(batch)

    # The worker uses its own sessions, so it must see a committed batch
    # before it starts. This commit is intentional.
    session.commit()

    try:
        runner.start(batch_id)
    except BatchAlreadyRunningError as exc:
        batch.status = BatchStatus.PENDING
        session.add(batch)
        session.commit()
        raise ConflictError("Another batch was just started.") from exc
    except Exception as exc:
        logger.exception("Impossible de démarrer le lot %s.", batch_id)
        batch.status = BatchStatus.PENDING
        session.add(batch)
        session.commit()
        raise InternalError(f"Could not start the browser: {exc}") from exc

    return RunResponse(
        batch_id=batch_id,
        status=batch.status,
        queued_tasks=queued,
        retried_errors=retried,
    )


def stop_batch(
    session: Session,
    runner: BatchRunner,
    batch_id: int,
) -> StopResponse:
    """Ask the worker to stop the batch after the current safe point."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise BatchNotFoundError()

    state = runner.status
    if state is None or state.batch_id != batch_id:
        raise ConflictError("This batch is not running.")

    runner.request_stop()
    return StopResponse(batch_id=batch_id, stopping=True)


def get_runner_state(runner: BatchRunner) -> RunnerState:
    """Return the live state of the background worker."""
    state = runner.status
    if state is None:
        return RunnerState(busy=False)
    return RunnerState(
        busy=True,
        batch_id=state.batch_id,
        task_id=state.task_id,
        started_at=state.started_at,
        processed_tasks=state.processed_tasks,
    )
