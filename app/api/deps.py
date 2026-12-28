"""Shared FastAPI dependencies."""

from typing import Annotated

from fastapi import Depends

from app.worker.runner import BatchRunner
from app.worker.runner import runner as default_runner


def get_runner() -> BatchRunner:
    """Return the application-wide background worker."""
    return default_runner


RunnerDep = Annotated[BatchRunner, Depends(get_runner)]
