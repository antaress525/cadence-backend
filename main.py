"""Entry point for the Cadence API.

Run with ``uv run main.py`` or ``uvicorn main:app``; the application itself
lives in ``app.main``.
"""

from app.main import app, main

__all__ = ["app", "main"]


if __name__ == "__main__":
    main()
