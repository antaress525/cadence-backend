"""Generated article response model."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Text
from sqlmodel import Field, Relationship, SQLModel

from app.models.base import BigIntPrimaryKey, utcnow

if TYPE_CHECKING:
    from app.models.task import ArticleTask


class ArticleResponse(SQLModel, table=True):
    __tablename__ = "article_responses"

    id: int | None = Field(
        default=None, primary_key=True, sa_type=BigIntPrimaryKey
    )
    article_task_id: int = Field(
        foreign_key="article_tasks.id", ondelete="CASCADE", unique=True
    )
    content: str = Field(sa_type=Text)
    created_at: datetime = Field(default_factory=utcnow)

    task: "ArticleTask" = Relationship(back_populates="response")
