"""Batch execution endpoints backed by the Playwright worker."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel
from sqlmodel import col, select

from database import SessionDep
from formatting import HumanDateTimeOptional
from models import (
    ArticleTask,
    BatchStatus,
    GenerationBatch,
    TaskStatus,
)
from runner import (
    PROMPT_MARKER,
    BatchAlreadyRunningError,
    BatchRunner,
    task_counts,
)
from runner import runner as default_runner

router = APIRouter(tags=["runs"])

logger = logging.getLogger(__name__)


class RunResponse(BaseModel):
    """A batch accepted by the background worker."""

    batch_id: int
    status: BatchStatus
    queued_tasks: int
    retried_errors: int


class StopResponse(BaseModel):
    """Acknowledgement that a running batch was asked to stop."""

    batch_id: int
    stopping: bool


class RunnerState(BaseModel):
    """Live state of the single background worker."""

    busy: bool
    batch_id: int | None = None
    task_id: int | None = None
    started_at: HumanDateTimeOptional = None
    processed_tasks: int = 0


def get_runner() -> BatchRunner:
    return default_runner


RunnerDep = Annotated[BatchRunner, Depends(get_runner)]


@router.post("/batches/{batch_id}/run", status_code=202)
async def run_batch(
    session: SessionDep,
    runner: RunnerDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
    retry_errors: Annotated[
        bool,
        Query(
            description=(
                "Remet les tâches en erreur dans la file avant de lancer."
            )
        ),
    ] = False,
) -> RunResponse:
    """Start generating the batch's queued tasks in the background."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Batch not found")

    if runner.busy:
        state = runner.status
        current = state.batch_id if state else None
        raise HTTPException(
            status_code=409,
            detail=(
                f"Le lot {current} est déjà en cours d'exécution. "
                "Un seul lot peut tourner à la fois."
            ),
        )

    if PROMPT_MARKER not in batch.prompt_template:
        raise HTTPException(
            status_code=422,
            detail=(
                "Le squelette du prompt ne contient pas le marqueur "
                f"{PROMPT_MARKER}. Ajoutez-le à l'endroit où le thème doit "
                "être inséré."
            ),
        )

    counts = task_counts(session, batch_id)
    queued = counts.get(TaskStatus.QUEUED, 0)
    errors = counts.get(TaskStatus.ERROR, 0)
    retried = 0

    if retry_errors and errors:
        error_tasks = session.exec(
            select(ArticleTask).where(
                col(ArticleTask.generation_batch_id) == batch_id,
                col(ArticleTask.status) == TaskStatus.ERROR,
            )
        ).all()
        for task in error_tasks:
            task.status = TaskStatus.QUEUED
            task.error_message = None
            session.add(task)
        retried = len(error_tasks)
        queued += retried
        errors -= retried

    if queued == 0:
        detail = "Aucune tâche en attente pour ce lot."
        if errors and not retry_errors:
            detail += (
                " Les tâches en erreur ne sont pas relancées : utilisez "
                "retry_errors=true pour les remettre dans la file."
            )
        raise HTTPException(status_code=409, detail=detail)

    batch.status = BatchStatus.PROCESSING
    batch.finished_at = None
    session.add(batch)
    session.flush()

    counts = task_counts(session, batch_id)
    batch.failed_count = counts.get(TaskStatus.ERROR, 0)
    session.add(batch)

    # The worker uses its own sessions, so it must see a committed batch
    # before it starts. This commit is intentional.
    session.commit()

    try:
        runner.start(batch_id)
    except BatchAlreadyRunningError as exc:
        batch.status = BatchStatus.PENDING
        session.add(batch)
        session.commit()
        raise HTTPException(
            status_code=409,
            detail="Un autre lot vient d'être lancé.",
        ) from exc
    except Exception as exc:
        logger.exception("Impossible de démarrer le lot %s.", batch_id)
        batch.status = BatchStatus.PENDING
        session.add(batch)
        session.commit()
        raise HTTPException(
            status_code=500,
            detail=f"Impossible de démarrer le navigateur : {exc}",
        ) from exc

    return RunResponse(
        batch_id=batch_id,
        status=batch.status,
        queued_tasks=queued,
        retried_errors=retried,
    )


@router.post("/batches/{batch_id}/stop", status_code=202)
async def stop_batch(
    session: SessionDep,
    runner: RunnerDep,
    batch_id: Annotated[int, Path(ge=1, description="The batch ID.")],
) -> StopResponse:
    """Ask the worker to stop the batch after the current safe point."""
    batch = session.get(GenerationBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Batch not found")

    state = runner.status
    if state is None or state.batch_id != batch_id:
        raise HTTPException(
            status_code=409,
            detail="Ce lot n'est pas en cours d'exécution.",
        )

    runner.request_stop()
    return StopResponse(batch_id=batch_id, stopping=True)


@router.get("/runner")
def get_runner_state(runner: RunnerDep) -> RunnerState:
    """Return the live state of the background worker."""
    state = runner.status
    if state is None:
        return RunnerState(busy=False)
    return RunnerState(
        busy=True,
        batch_id=state.batch_id,
        task_id=state.task_id,
        started_at=state.started_at,
        processed_tasks=state.processed_tasks,
    )
