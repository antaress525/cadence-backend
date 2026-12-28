"""Task response schemas (API v1)."""

from pydantic import BaseModel, ConfigDict, computed_field

from app.core.formatting import HumanDateTime
from app.models import BatchStatus, TaskStatus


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
