"""Batch execution endpoints backed by the Playwright worker (API v1)."""

from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.api.deps import RunnerDep
from app.core.database import SessionDep
from app.schemas.v1.runs import RunnerState, RunResponse, StopResponse
from app.services.v1 import runs as runs_service

router = APIRouter(tags=["runs"])


@router.post("/batches/{batch_id}/run", status_code=202)
async def run_batch(
    session: SessionDep,
    runner: RunnerDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
    retry_errors: Annotated[
        bool,
        Query(description="Requeue failed tasks before starting."),
    ] = False,
) -> RunResponse:
    """Start generating the batch's queued tasks in the background."""
    return runs_service.start_batch(
        session, runner, batch_id, retry_errors=retry_errors
    )


@router.post("/batches/{batch_id}/stop", status_code=202)
async def stop_batch(
    session: SessionDep,
    runner: RunnerDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
) -> StopResponse:
    """Ask the worker to stop the batch after the current safe point."""
    return runs_service.stop_batch(session, runner, batch_id)


@router.get("/runner")
def get_runner_state(runner: RunnerDep) -> RunnerState:
    """Return the live state of the background worker."""
    return runs_service.get_runner_state(runner)
