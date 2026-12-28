"""Article task model."""

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel

from app.models.base import BigIntPrimaryKey, utcnow
from app.models.enums import TaskStatus

if TYPE_CHECKING:
    from app.models.batch import GenerationBatch
    from app.models.response import ArticleResponse

THEME_MAX_LENGTH = 500


class ArticleTask(SQLModel, table=True):
    __tablename__ = "article_tasks"
    __table_args__ = (UniqueConstraint("generation_batch_id", "row_index"),)

    id: int | None = Field(
        default=None, primary_key=True, sa_type=BigIntPrimaryKey
    )
    generation_batch_id: int = Field(
        foreign_key="generation_batches.id", ondelete="CASCADE", index=True
    )
    row_index: int = Field(ge=0)
    theme: str = Field(max_length=THEME_MAX_LENGTH)
    status: TaskStatus = Field(default=TaskStatus.QUEUED, index=True)
    error_message: str | None = Field(default=None, max_length=1000)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(
        default_factory=utcnow, sa_column_kwargs={"onupdate": utcnow}
    )

    batch: "GenerationBatch" = Relationship(back_populates="tasks")
    response: Optional["ArticleResponse"] = Relationship(
        back_populates="task",
        cascade_delete=True,
        passive_deletes=True,
    )
