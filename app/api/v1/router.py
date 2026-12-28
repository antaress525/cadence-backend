"""Version 1 API router, mounted under ``/api/v1``."""

from fastapi import APIRouter

from app.api.v1 import batches, dashboard, runs, tasks, ws

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(batches.router)
api_v1_router.include_router(dashboard.router)
api_v1_router.include_router(tasks.router)
api_v1_router.include_router(runs.router)
api_v1_router.include_router(ws.router)
