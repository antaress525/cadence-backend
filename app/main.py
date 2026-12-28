"""Cadence FastAPI application."""

import logging
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.v1.router import api_v1_router
from app.core.database import init_db
from app.services.v1.errors import ServiceError
from app.worker.runner import recover_interrupted_runs, runner


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    init_db()
    recover_interrupted_runs()
    yield
    await runner.shutdown()


def create_app() -> FastAPI:
    """Build the FastAPI application."""
    application = FastAPI(title="Cadence", lifespan=lifespan)

    @application.exception_handler(ServiceError)
    async def handle_service_error(
        _request: Request, exc: ServiceError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
        )

    application.include_router(api_v1_router)

    @application.get("/")
    def root() -> dict[str, str]:
        return {"message": "Cadence API"}

    return application


app = create_app()


def main() -> None:
    """Run the FastAPI development server with auto-reload."""
    uvicorn.run(
        "app.main:app",
        host=os.getenv("CADENCE_HOST", "127.0.0.1"),
        port=int(os.getenv("CADENCE_PORT", "8000")),
        reload=True,
    )


if __name__ == "__main__":
    main()
