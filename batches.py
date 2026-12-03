"""Batch (lot) endpoints."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func
from sqlmodel import col, select

from database import SessionDep
from formatting import HumanDateTime, HumanDateTimeOptional
from models import BatchStatus, GenerationBatch
from search import ESCAPE, like_pattern

router = APIRouter(prefix="/batches", tags=["batches"])

PAGE_SIZE = 20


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
