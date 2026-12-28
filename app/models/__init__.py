"""Database models mirroring ``database.md``.

Imports every model so SQLModel registers the tables and relationships before
use.
"""

from app.models.batch import GenerationBatch
from app.models.enums import BatchStatus, TaskStatus
from app.models.response import ArticleResponse
from app.models.task import THEME_MAX_LENGTH, ArticleTask

__all__ = [
    "THEME_MAX_LENGTH",
    "ArticleResponse",
    "ArticleTask",
    "BatchStatus",
    "GenerationBatch",
    "TaskStatus",
]
