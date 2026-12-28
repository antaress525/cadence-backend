"""Batch business logic (API v1)."""

from pathlib import PurePath

from sqlalchemy import func
from sqlmodel import Session, col, select

from app.core.constants import PROMPT_MARKER
from app.core.formatting import batch_display_name
from app.core.search import ESCAPE, like_pattern
from app.models import ArticleResponse, ArticleTask, GenerationBatch
from app.schemas.v1.batches import BatchDetail, BatchPage, BatchSummary
from app.services.v1.errors import (
    BatchNotFoundError,
    InvalidRequestError,
    UnprocessableError,
    UnsupportedMediaTypeError,
)
from app.services.v1.excel import (
    SUPPORTED_SUFFIXES,
    WorkbookError,
    extract_themes,
)

PAGE_SIZE = 20
SEPARATOR_LINE = "_" * 50
ARTICLE_SEPARATOR = "\n\n\n\n" + "\n".join([SEPARATOR_LINE] * 3) + "\n"


def list_batches(
    session: Session,
    *,
    page: int,
    search: str | None,
) -> BatchPage:
    """List batches, newest first, with pagination and search."""
    statement = select(GenerationBatch)
    count_statement = select(func.count()).select_from(GenerationBatch)

    if search:
        condition = col(GenerationBatch.file_name).ilike(
            like_pattern(search), escape=ESCAPE
        )
        statement = statement.where(condition)
        count_statement = count_statement.where(condition)

    total = session.exec(count_statement).one()
    batches = session.exec(
        statement.order_by(
            col(GenerationBatch.created_at).desc(),
            col(GenerationBatch.id).desc(),
        )
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    ).all()

    return BatchPage(
        items=[BatchSummary.model_validate(batch) for batch in batches],
        total=total,
        page=page,
        pages=(total + PAGE_SIZE - 1) // PAGE_SIZE,
    )


def create_batch(
    session: Session,
    *,
    file_name: str,
    prompt_template: str,
    data: bytes,
) -> BatchDetail:
    """Validate the upload and create a batch with one task per Excel row."""
    if not file_name:
        raise InvalidRequestError("The file name is missing.")
    if PurePath(file_name).suffix.lower() not in SUPPORTED_SUFFIXES:
        raise UnsupportedMediaTypeError(
            "Unsupported format: use an .xlsx or .xlsm file."
        )
    if len(file_name) > 255:
        raise InvalidRequestError("The file name exceeds 255 characters.")
    if not prompt_template.strip():
        raise UnprocessableError("The prompt template is empty.")
    if PROMPT_MARKER not in prompt_template:
        raise UnprocessableError(
            "The prompt template does not contain the marker "
            f"{PROMPT_MARKER}. Add it where the theme should be inserted."
        )

    try:
        themes = extract_themes(data)
    except WorkbookError as exc:
        raise InvalidRequestError(str(exc)) from exc

    batch = GenerationBatch(
        file_name=file_name,
        prompt_template=prompt_template,
        total_rows=len(themes),
    )
    session.add(batch)
    session.flush()
    assert batch.id is not None
    session.add_all(
        ArticleTask(
            generation_batch_id=batch.id,
            row_index=row_index,
            theme=theme,
        )
        for row_index, theme in enumerate(themes)
    )
    session.flush()

    return BatchDetail.model_validate(batch)


def get_batch(session: Session, batch_id: int) -> BatchDetail:
    """Return one batch with its prompt template."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise BatchNotFoundError()
    return BatchDetail.model_validate(batch)


def delete_batch(session: Session, batch_id: int) -> None:
    """Delete a batch and, by cascade, its tasks and responses."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise BatchNotFoundError()
    session.delete(batch)


def build_batch_download(session: Session, batch_id: int) -> tuple[str, str]:
    """Return the download file name and joined Markdown of a batch."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise BatchNotFoundError()

    contents = session.exec(
        select(ArticleResponse.content)
        .join(
            ArticleTask,
            col(ArticleResponse.article_task_id) == col(ArticleTask.id),
        )
        .where(ArticleTask.generation_batch_id == batch_id)
        .order_by(col(ArticleTask.row_index))
    ).all()
    file_name = f"{batch_display_name(batch.file_name)}.md"
    return file_name, ARTICLE_SEPARATOR.join(contents)
