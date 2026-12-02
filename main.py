import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from database import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(title="Cadence", lifespan=lifespan)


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
