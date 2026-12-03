import enum
from datetime import UTC, datetime
from typing import Optional

from sqlalchemy import BigInteger, Integer, Text, UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel

# SQLite only auto-increments an INTEGER PRIMARY KEY, so BIGINT needs a variant.
BigIntPrimaryKey = BigInteger().with_variant(Integer, "sqlite")

THEME_MAX_LENGTH = 500


class BatchStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class TaskStatus(str, enum.Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    ERROR = "ERROR"


def _now() -> datetime:
    return datetime.now(UTC)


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
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(
        default_factory=_now, sa_column_kwargs={"onupdate": _now}
    )
    finished_at: datetime | None = Field(default=None)

    tasks: list["ArticleTask"] = Relationship(
        back_populates="batch",
        cascade_delete=True,
        passive_deletes=True,
        sa_relationship_kwargs={"order_by": "ArticleTask.row_index"},
    )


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
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(
        default_factory=_now, sa_column_kwargs={"onupdate": _now}
    )

    batch: GenerationBatch = Relationship(back_populates="tasks")
    response: Optional["ArticleResponse"] = Relationship(
        back_populates="task",
        cascade_delete=True,
        passive_deletes=True,
    )


class ArticleResponse(SQLModel, table=True):
    __tablename__ = "article_responses"

    id: int | None = Field(
        default=None, primary_key=True, sa_type=BigIntPrimaryKey
    )
    article_task_id: int = Field(
        foreign_key="article_tasks.id", ondelete="CASCADE", unique=True
    )
    content: str = Field(sa_type=Text)
    created_at: datetime = Field(default_factory=_now)

    task: ArticleTask = Relationship(back_populates="response")
