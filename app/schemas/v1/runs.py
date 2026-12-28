"""Batch execution response schemas (API v1)."""

from pydantic import BaseModel

from app.core.formatting import HumanDateTimeOptional
from app.models import BatchStatus


class RunResponse(BaseModel):
    """A batch accepted by the background worker."""

    batch_id: int
    status: BatchStatus
    queued_tasks: int
    retried_errors: int


class StopResponse(BaseModel):
    """Acknowledgement that a running batch was asked to stop."""

    batch_id: int
    stopping: bool


class RunnerState(BaseModel):
    """Live state of the single background worker."""

    busy: bool
    batch_id: int | None = None
    task_id: int | None = None
    started_at: HumanDateTimeOptional = None
    processed_tasks: int = 0
