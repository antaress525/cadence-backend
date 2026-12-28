"""Batch response schemas (API v1)."""

from pydantic import BaseModel, ConfigDict, computed_field

from app.core.formatting import (
    HumanDateTime,
    HumanDateTimeOptional,
    batch_display_name,
)
from app.models import BatchStatus


class BatchSummary(BaseModel):
    """A batch as shown in the list, without its full prompt template."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    file_name: str
    status: BatchStatus
    total_rows: int
    completed_count: int
    failed_count: int
    created_at: HumanDateTime
    updated_at: HumanDateTime
    finished_at: HumanDateTimeOptional

    @computed_field
    @property
    def name(self) -> str:
        """File name without its extension, first letter upper, rest lower."""
        return batch_display_name(self.file_name)


class BatchDetail(BatchSummary):
    """A single batch, including the prompt template used for its tasks."""

    prompt_template: str


class BatchPage(BaseModel):
    """One page of batches."""

    items: list[BatchSummary]
    total: int
    page: int
    pages: int
