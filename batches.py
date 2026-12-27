"""Batch (lot) endpoints."""

import re
from pathlib import PurePath
from typing import Annotated
from urllib.parse import quote

from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Path,
    Query,
    Response,
    UploadFile,
)
from pydantic import BaseModel, ConfigDict, computed_field
from sqlalchemy import func
from sqlmodel import col, select

from database import SessionDep
from excel import SUPPORTED_SUFFIXES, WorkbookError, extract_themes
from formatting import HumanDateTime, HumanDateTimeOptional
from models import (
    ArticleResponse,
    ArticleTask,
    BatchStatus,
    GenerationBatch,
)
from runner import PROMPT_MARKER
from search import ESCAPE, like_pattern

router = APIRouter(prefix="/batches", tags=["batches"])

PAGE_SIZE = 20
MAX_REQUEST_BYTES = 10 * 1024 * 1024
MAX_PROMPT_TEMPLATE_BYTES = 1024 * 1024
SEPARATOR_LINE = "_" * 50
ARTICLE_SEPARATOR = "\n\n\n\n" + "\n".join([SEPARATOR_LINE] * 3) + "\n"


def batch_display_name(file_name: str) -> str:
    """File name without its extension, first letter upper, rest lower."""
    stem = PurePath(file_name).stem
    return stem[:1].upper() + stem[1:].lower()


def _download_disposition(file_name: str) -> str:
    if file_name.isascii():
        safe = re.sub(r'["\\\r\n]', "_", file_name)
        return f'attachment; filename="{safe}"'
    fallback = re.sub(
        r"[^A-Za-z0-9._ -]", "_", file_name.encode("ascii", "ignore").decode()
    )
    fallback = fallback or "batch.md"
    return (
        f'attachment; filename="{fallback}"; '
        f"filename*=UTF-8''{quote(file_name)}"
    )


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


@router.get("")
def list_batches(
    session: SessionDep,
    page: Annotated[
        int, Query(ge=1, description="Page number, starting at 1.")
    ] = 1,
    search: Annotated[
        str | None,
        Query(
            max_length=255,
            description="Case-insensitive search on the file name.",
        ),
    ] = None,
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


@router.post(
    "",
    status_code=201,
    max_body_size=MAX_REQUEST_BYTES,
    form_limits={
        "max_files": 1,
        "max_fields": 1,
        "max_part_size": MAX_PROMPT_TEMPLATE_BYTES,
    },
)
def create_batch(
    session: SessionDep,
    file: Annotated[
        UploadFile,
        File(
            description=(
                "Excel workbook (.xlsx or .xlsm). Tasks are read from the "
                "first column of the first sheet, without a header row."
            )
        ),
    ],
    prompt_template: Annotated[
        str,
        Form(
            description=(
                "Prompt template (required). The marker "
                "XXXXXXXXXXXXXXXXXXXXXXX is replaced by each task's theme "
                "at generation time."
            )
        ),
    ],
) -> BatchDetail:
    """Create a batch and one queued task per non-empty Excel row."""
    file_name = PurePath(file.filename or "").name
    if not file_name:
        raise HTTPException(
            status_code=400, detail="The file name is missing."
        )
    if PurePath(file_name).suffix.lower() not in SUPPORTED_SUFFIXES:
        raise HTTPException(
            status_code=415,
            detail="Unsupported format: use an .xlsx or .xlsm file.",
        )
    if len(file_name) > 255:
        raise HTTPException(
            status_code=400,
            detail="The file name exceeds 255 characters.",
        )
    if not prompt_template.strip():
        raise HTTPException(
            status_code=422, detail="The prompt template is empty."
        )
    if PROMPT_MARKER not in prompt_template:
        raise HTTPException(
            status_code=422,
            detail=(
                "The prompt template does not contain the marker "
                f"{PROMPT_MARKER}. Add it where the theme should be "
                "inserted."
            ),
        )

    try:
        themes = extract_themes(file.file.read())
    except WorkbookError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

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


@router.get("/{batch_id}/download")
def download_batch(
    session: SessionDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
) -> Response:
    """Download a batch's generated articles as a single Markdown file."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Batch not found")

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
    return Response(
        content=ARTICLE_SEPARATOR.join(contents),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": _download_disposition(file_name)},
    )


@router.get("/{batch_id}")
def get_batch(
    session: SessionDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
) -> BatchDetail:
    """Return one batch with its prompt template."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Batch not found")
    return BatchDetail.model_validate(batch)


@router.delete("/{batch_id}", status_code=204)
def delete_batch(
    session: SessionDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
) -> None:
    """Delete a batch and, by cascade, its tasks and responses."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Batch not found")
    session.delete(batch)
