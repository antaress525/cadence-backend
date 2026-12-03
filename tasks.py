"""Task endpoints for a batch."""

from typing import Annotated, Any, cast

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from database import SessionDep
from formatting import HumanDateTime
from models import ArticleTask, GenerationBatch, TaskStatus
from search import ESCAPE, like_pattern

router = APIRouter(prefix="/batches", tags=["tasks"])

PAGE_SIZE = 20


class TaskResponse(BaseModel):
    """The article generated for a task, if any."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    content: str
    created_at: HumanDateTime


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
