"""Generation batch model."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Text
from sqlmodel import Field, Relationship, SQLModel

from app.models.base import BigIntPrimaryKey, utcnow
from app.models.enums import BatchStatus

if TYPE_CHECKING:
    from app.models.task import ArticleTask


class GenerationBatch(SQLModel, table=True):
    __tablename__ = "generation_batches"

    id: int | None = Field(
        default=None, primary_key=True, sa_type=BigIntPrimaryKey
    )
    file_name: str = Field(max_length=255)
    prompt_template: str = Field(sa_type=Text)
    total_rows: int = Field(default=0, ge=0)
    completed_count: int = Field(default=0, ge=0)
    failed_count: int = Field(default=0, ge=0)
    status: BatchStatus = Field(default=BatchStatus.PENDING, index=True)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(
        default_factory=utcnow, sa_column_kwargs={"onupdate": utcnow}
    )
    finished_at: datetime | None = Field(default=None)

    tasks: list["ArticleTask"] = Relationship(
        back_populates="batch",
        cascade_delete=True,
        passive_deletes=True,
        sa_relationship_kwargs={"order_by": "ArticleTask.row_index"},
    )
