# AGENTS.md

## Project state

This is a local FastAPI app under construction. `main.py` defines the ASGI `app` and a minimal `/` route; the `README.md` documents setup, the API and the tests. Tests live in `tests/` and run with `uv run pytest` (in-memory SQLite, no `cadence.db` side effects). Ruff and ty are configured in `pyproject.toml`; there is no CI yet.

The batch execution path is now in place: `POST /batches/{id}/run` starts `runner.py`, which drives `deepseek.py` with Playwright through a persistent browser profile, one new chat per task, with random pauses. `runs.py` also exposes `/batches/{id}/stop` and `/runner`. `POST /batches/{id}/tasks/{task_id}/retry` requeues a single failed task and starts a targeted run, only while the worker is idle. During development the browser is headed unless `CADENCE_HEADLESS=true`.

Live progress is pushed over `WS /ws/runner` (`ws.py`): the runner publishes a full JSON snapshot to the in-process `EventBroker` in `events.py` on every state change. Each message is a complete state, so clients simply replace their local state and reconnecting is enough to recover. The REST `/runner` endpoint stays as a point-in-time fallback.

## Project brief

`project-brief.md` defines the target product: a local FastAPI + Vue.js app that automates ~200–300 DeepSeek web-UI article generations per batch over 24–48h. It must use the official web interface via a persistent browser profile, open a new chat per task, insert random pauses, and persist resumable statuses (`QUEUED`, `RUNNING`, `SUCCESS`, `ERROR`) in the database. Read it before designing features, data models, or the execution flow.

The stack is a FastAPI back-end driving a Playwright worker (HTML parsed with Selectolax) with SQLite persistence, plus a Vue.js front-end.

`database.md` contains the canonical schema: `GenerationBatch` 1..* `ArticleTask` 1..0..1 `ArticleResponse`. Keep models and migrations aligned with it. Batch statuses are `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`; task statuses are `QUEUED`, `RUNNING`, `SUCCESS`, `ERROR`.

## Environment and commands

- Python 3.13, dependencies managed by **uv** (`uv.lock` is committed, `.venv/` is not).
- Install/sync dependencies: `uv sync`
- Add a dependency: `uv add <package>` (do not use bare `pip`)
- Start the dev server: `uv run main.py` (uvicorn with reload on `127.0.0.1:8000`)
- Run any Python tool through uv: `uv run <command>` (e.g. `uv run pytest`)
- Lint: `uv run ruff check .`
- Format check: `uv run ruff format --check .`
- Typecheck: `uv run ty check`

## Database

- SQLModel (on top of SQLAlchemy) with SQLite. `database.py` holds the engine, `SessionLocal`, the `get_db` dependency, and `init_db`; `models.py` mirrors `database.md` (`GenerationBatch`, `ArticleTask`, `ArticleResponse`).
- `get_db` commits after a successful request and rolls back on an exception. Do not commit mid-endpoint unless a partial transaction is intentional.
- `init_db()` runs in the FastAPI lifespan and calls `SQLModel.metadata.create_all`, so tables appear on startup. There are no migrations yet — add Alembic before the schema starts changing.
- Override the default `sqlite:///./cadence.db` with `CADENCE_DATABASE_URL`.
- Status columns use the `BatchStatus` / `TaskStatus` Python enums and store their string values.

## FastAPI conventions

- `fastapi[standard]` is installed, which provides the `fastapi` CLI (`fastapi dev`, `fastapi run`).
- The ASGI app is `app` in `main.py`; `fastapi dev` and `uvicorn main:app` both work as alternatives to `uv run main.py`.
