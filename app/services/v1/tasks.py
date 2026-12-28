"""Task business logic (API v1)."""

import logging
from typing import Any, cast

from sqlalchemy import func
from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, select

from app.core.search import ESCAPE, like_pattern
from app.models import ArticleTask, BatchStatus, GenerationBatch, TaskStatus
from app.schemas.v1.tasks import TaskPage, TaskRetryResponse, TaskSummary
from app.services.v1.errors import (
    BatchNotFoundError,
    ConflictError,
    InternalError,
    TaskNotFoundError,
)
from app.worker.runner import (
    BatchAlreadyRunningError,
    BatchRunner,
    task_counts,
)

logger = logging.getLogger(__name__)

PAGE_SIZE = 20


def list_tasks(
    session: Session,
    batch_id: int,
    *,
    page: int,
    search: str | None,
    status: TaskStatus | None,
) -> TaskPage:
    """List one batch's tasks in row order, with pagination and filters."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise BatchNotFoundError()

    statement = select(ArticleTask).where(
        col(ArticleTask.generation_batch_id) == batch_id
    )
    count_statement = (
        select(func.count())
        .select_from(ArticleTask)
        .where(col(ArticleTask.generation_batch_id) == batch_id)
    )

    if search:
        condition = col(ArticleTask.theme).ilike(
            like_pattern(search), escape=ESCAPE
        )
        statement = statement.where(condition)
        count_statement = count_statement.where(condition)

    if status is not None:
        condition = col(ArticleTask.status) == status
        statement = statement.where(condition)
        count_statement = count_statement.where(condition)

    total = session.exec(count_statement).one()
    tasks = session.exec(
        statement.options(selectinload(cast(Any, ArticleTask.response)))
        .order_by(col(ArticleTask.row_index))
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    ).all()

    return TaskPage(
        items=[TaskSummary.model_validate(task) for task in tasks],
        total=total,
        page=page,
        pages=(total + PAGE_SIZE - 1) // PAGE_SIZE,
    )


def retry_task(
    session: Session,
    runner: BatchRunner,
    batch_id: int,
    task_id: int,
) -> TaskRetryResponse:
    """Requeue one failed task and run it while the worker is idle.

    Only tasks in the ``ERROR`` status can be retried, and no batch may be
    running: a single browser profile serves every run.
    """
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise BatchNotFoundError()

    task = session.get(ArticleTask, task_id)
    if task is None or task.generation_batch_id != batch_id:
        raise TaskNotFoundError()

    if runner.busy:
        state = runner.status
        current = state.batch_id if state else None
        raise ConflictError(
            f"Batch {current} is already running. "
            "Wait for it to finish before retrying a task."
        )

    if task.status is not TaskStatus.ERROR:
        raise ConflictError("Only failed tasks can be retried.")

    previous_error = task.error_message
    previous_batch_status = batch.status
    previous_finished_at = batch.finished_at
    previous_completed_count = batch.completed_count
    previous_failed_count = batch.failed_count

    task.status = TaskStatus.QUEUED
    task.error_message = None
    session.add(task)

    batch.status = BatchStatus.PROCESSING
    batch.finished_at = None
    session.add(batch)
    session.flush()

    counts = task_counts(session, batch_id)
    batch.completed_count = counts.get(TaskStatus.SUCCESS, 0)
    batch.failed_count = counts.get(TaskStatus.ERROR, 0)
    session.add(batch)

    # The worker uses its own sessions and must see the requeued task.
    session.commit()

    try:
        runner.start(batch_id, task_id=task_id)
    except Exception as exc:
        task.status = TaskStatus.ERROR
        task.error_message = previous_error
        batch.status = previous_batch_status
        batch.finished_at = previous_finished_at
        batch.completed_count = previous_completed_count
        batch.failed_count = previous_failed_count
        session.add(task)
        session.add(batch)
        session.commit()

        if isinstance(exc, BatchAlreadyRunningError):
            raise ConflictError(
                "Another batch was just started. Try again once it has "
                "finished."
            ) from exc
        logger.exception("Impossible de relancer la tâche %s.", task_id)
        raise InternalError(f"Could not start the browser: {exc}") from exc

    return TaskRetryResponse(
        batch_id=batch_id,
        task_id=task_id,
        task_status=task.status,
        batch_status=batch.status,
    )
