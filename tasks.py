"""Task endpoints for a batch."""

import logging
from typing import Annotated, Any, cast

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, computed_field
from sqlalchemy import func
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from database import SessionDep
from formatting import HumanDateTime
from models import ArticleTask, BatchStatus, GenerationBatch, TaskStatus
from runner import BatchAlreadyRunningError, task_counts
from runs import RunnerDep
from search import ESCAPE, like_pattern

router = APIRouter(prefix="/batches", tags=["tasks"])

logger = logging.getLogger(__name__)

PAGE_SIZE = 20


class TaskResponse(BaseModel):
    """The article generated for a task, if any."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    content: str
    created_at: HumanDateTime

    @computed_field
    @property
    def word_count(self) -> int:
        """Number of whitespace-separated words in the generated article."""
        return len(self.content.split())


class TaskSummary(BaseModel):
    """A task with its status, current error and generated response, if any."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    generation_batch_id: int
    row_index: int
    theme: str
    status: TaskStatus
    error_message: str | None
    created_at: HumanDateTime
    updated_at: HumanDateTime
    response: TaskResponse | None = None


class TaskPage(BaseModel):
    """One page of tasks."""

    items: list[TaskSummary]
    total: int
    page: int
    pages: int


class TaskRetryResponse(BaseModel):
    """A failed task put back in the queue for a targeted run."""

    batch_id: int
    task_id: int
    task_status: TaskStatus
    batch_status: BatchStatus


@router.get("/{batch_id}/tasks")
def list_batch_tasks(
    session: SessionDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
    page: Annotated[
        int, Query(ge=1, description="Page number, starting at 1.")
    ] = 1,
    search: Annotated[
        str | None,
        Query(
            max_length=500,
            description="Case-insensitive search on the theme.",
        ),
    ] = None,
    status: Annotated[
        TaskStatus | None,
        Query(description="Only return tasks with this status."),
    ] = None,
) -> TaskPage:
    """List one batch's tasks, in row order, with pagination and filters."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Batch not found")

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


@router.post("/{batch_id}/tasks/{task_id}/retry", status_code=202)
async def retry_task(
    session: SessionDep,
    runner: RunnerDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
    task_id: Annotated[int, Path(ge=1, description="The task ID.")],
) -> TaskRetryResponse:
    """Requeue one failed task and run it while the worker is idle.

    Only tasks in the ``ERROR`` status can be retried, and no batch may be
    running: a single browser profile serves every run.
    """
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Batch not found")

    task = session.get(ArticleTask, task_id)
    if task is None or task.generation_batch_id != batch_id:
        raise HTTPException(status_code=404, detail="Task not found")

    if runner.busy:
        state = runner.status
        current = state.batch_id if state else None
        raise HTTPException(
            status_code=409,
            detail=(
                f"Le lot {current} est déjà en cours d'exécution. "
                "Attendez la fin avant de relancer une tâche."
            ),
        )

    if task.status is not TaskStatus.ERROR:
        raise HTTPException(
            status_code=409,
            detail="Seules les tâches en erreur peuvent être relancées.",
        )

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
            raise HTTPException(
                status_code=409,
                detail=(
                    "Un lot vient d'être lancé. Réessayez une fois qu'il "
                    "est terminé."
                ),
            ) from exc
        logger.exception("Impossible de relancer la tâche %s.", task_id)
        raise HTTPException(
            status_code=500,
            detail=f"Impossible de démarrer le navigateur : {exc}",
        ) from exc

    return TaskRetryResponse(
        batch_id=batch_id,
        task_id=task_id,
        task_status=task.status,
        batch_status=batch.status,
    )
