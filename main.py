import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from dashboard import router as dashboard_router
from database import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    init_db()
    yield


app = FastAPI(title="Cadence", lifespan=lifespan)
app.include_router(dashboard_router)


@app.get("/")
async def root() -> dict[str, str]:
    return {"message": "Cadence API"}


def main() -> None:
    """Run the FastAPI development server with auto-reload."""
    uvicorn.run(
        "main:app",
        host=os.getenv("CADENCE_HOST", "127.0.0.1"),
        port=int(os.getenv("CADENCE_PORT", "8000")),
        reload=True,
    )


if __name__ == "__main__":
    main()
