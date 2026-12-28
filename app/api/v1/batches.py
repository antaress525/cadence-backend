"""Batch endpoints (API v1)."""

import re
from pathlib import PurePath
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Path, Query, Response, UploadFile

from app.core.database import SessionDep
from app.schemas.v1.batches import BatchDetail, BatchPage
from app.services.v1 import batches as batches_service

router = APIRouter(prefix="/batches", tags=["batches"])

MAX_REQUEST_BYTES = 10 * 1024 * 1024
MAX_PROMPT_TEMPLATE_BYTES = 1024 * 1024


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
    return batches_service.list_batches(session, page=page, search=search)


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
    return batches_service.create_batch(
        session,
        file_name=PurePath(file.filename or "").name,
        prompt_template=prompt_template,
        data=file.file.read(),
    )


@router.get("/{batch_id}/download")
def download_batch(
    session: SessionDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
) -> Response:
    """Download a batch's generated articles as a single Markdown file."""
    file_name, content = batches_service.build_batch_download(
        session, batch_id
    )
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": _download_disposition(file_name)},
    )


@router.get("/{batch_id}")
def get_batch(
    session: SessionDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
) -> BatchDetail:
    """Return one batch with its prompt template."""
    return batches_service.get_batch(session, batch_id)


@router.delete("/{batch_id}", status_code=204)
def delete_batch(
    session: SessionDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
) -> None:
    """Delete a batch and, by cascade, its tasks and responses."""
    batches_service.delete_batch(session, batch_id)
