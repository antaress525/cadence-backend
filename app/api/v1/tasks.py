"""Task endpoints (API v1)."""

from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.api.deps import RunnerDep
from app.core.database import SessionDep
from app.models import TaskStatus
from app.schemas.v1.tasks import TaskPage, TaskRetryResponse
from app.services.v1 import tasks as tasks_service

router = APIRouter(prefix="/batches", tags=["tasks"])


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
    return tasks_service.list_tasks(
        session,
        batch_id,
        page=page,
        search=search,
        status=status,
    )


@router.post("/{batch_id}/tasks/{task_id}/retry", status_code=202)
async def retry_task(
    session: SessionDep,
    runner: RunnerDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
    task_id: Annotated[int, Path(ge=1, description="The task ID.")],
) -> TaskRetryResponse:
    """Requeue one failed task and run it while the worker is idle."""
    return tasks_service.retry_task(session, runner, batch_id, task_id)
