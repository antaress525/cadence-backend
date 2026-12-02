import os

import uvicorn
from fastapi import FastAPI

app = FastAPI(title="Cadence")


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
