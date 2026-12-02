# AGENTS.md

## Project state

This is an early FastAPI scaffold, not yet a working API. `main.py` currently only prints a hello-world message; the `README.md` is empty. There are no tests, lint/typecheck config, CI, or app entrypoint yet — do not assume they exist.

## Project brief

`project-brief.md` defines the target product: a local FastAPI + Vue.js app that automates ~200–300 DeepSeek web-UI article generations per batch over 24–48h. It must use the official web interface via a persistent browser profile, open a new chat per task, insert random pauses, and persist resumable statuses (`QUEUED`, `RUNNING`, `SUCCESS`, `ERROR`) in the database. Read it before designing features, data models, or the execution flow.

The stack is a FastAPI back-end driving a Playwright worker (HTML parsed with Selectolax) with SQLite persistence, plus a Vue.js front-end.

`database.md` contains the canonical schema: `GenerationBatch` 1..* `ArticleTask` 1..0..1 `ArticleResponse`. Keep models and migrations aligned with it. Batch statuses are `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`; task statuses are `QUEUED`, `RUNNING`, `SUCCESS`, `ERROR`.

## Environment and commands

- Python 3.13, dependencies managed by **uv** (`uv.lock` is committed, `.venv/` is not).
- Install/sync dependencies: `uv sync`
- Add a dependency: `uv add <package>` (do not use bare `pip`)
- Run the placeholder script: `uv run main.py`
- Run any Python tool through uv: `uv run <command>` (e.g. `uv run pytest` once tests exist)

## FastAPI conventions

- `fastapi[standard]` is installed, which provides the `fastapi` CLI (`fastapi dev`, `fastapi run`).
- `fastapi dev` expects an ASGI `app`; there is none yet. When building the API, create `app = FastAPI()` in `main.py` (or a package module) and optionally declare `[tool.fastapi] entrypoint` in `pyproject.toml`.
- Load the `fastapi` skill before writing API code. It is symlinked at `.agents/skills/fastapi` from the installed package and contains current FastAPI practices (e.g. `Annotated` dependencies, `EventSourceResponse` for SSE).
