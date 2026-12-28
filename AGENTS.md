# AGENTS.md

## Project state

This is a local FastAPI app under construction. The root `main.py` is a thin entry point; `app/main.py` defines the ASGI `app`, the lifespan and the service-error handler. `main.py`/`app/main.py` expose a minimal `/` route; the `README.md` documents setup, the API and the tests. Tests live in `tests/` and run with `uv run pytest` (in-memory SQLite, no `cadence.db` side effects). Ruff and ty are configured in `pyproject.toml`; there is no CI yet.

The code is organized under `app/`: versioned routes directly in `app/api/v1/` (mounted under `/api/v1` by `app/api/v1/router.py`), Pydantic response schemas in `app/schemas/v1/`, business logic in `app/services/v1/`, models in `app/models/`, shared infrastructure in `app/core/`, and browser automation in `app/worker/`. Keep HTTP concerns in routes, validation/ORM queries in services, and domain errors mapped by the `ServiceError` handler.

The batch execution path is now in place: `POST /api/v1/batches/{id}/run` starts `app/worker/runner.py`, which drives `app/worker/deepseek.py` with Playwright through a persistent browser profile, one new chat per task, with random pauses. `app/api/v1/runs.py` also exposes `/api/v1/batches/{id}/stop` and `/api/v1/runner`. `POST /api/v1/batches/{id}/tasks/{task_id}/retry` requeues a single failed task and starts a targeted run, only while the worker is idle. During development the browser is headed unless `CADENCE_HEADLESS=true`.

Live progress is pushed over `WS /api/v1/ws/runner` (`app/api/v1/ws.py`): the runner publishes a full JSON snapshot to the in-process `EventBroker` in `app/core/events.py` on every state change. Each message is a complete state, so clients simply replace their local state and reconnecting is enough to recover. The REST `/api/v1/runner` endpoint stays as a point-in-time fallback.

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

- SQLModel (on top of SQLAlchemy) with SQLite. `app/core/database.py` holds the engine, `SessionLocal`, the `get_db` dependency, and `init_db`; `app/models/` mirrors `database.md` (`GenerationBatch`, `ArticleTask`, `ArticleResponse`).
- `get_db` commits after a successful request and rolls back on an exception. Do not commit mid-endpoint unless a partial transaction is intentional.
- `init_db()` runs in the FastAPI lifespan and calls `SQLModel.metadata.create_all`, so tables appear on startup. There are no migrations yet — add Alembic before the schema starts changing.
- Override the default `sqlite:///./cadence.db` with `CADENCE_DATABASE_URL`.
- Status columns use the `BatchStatus` / `TaskStatus` Python enums and store their string values.

## FastAPI conventions

- `fastapi[standard]` is installed, which provides the `fastapi` CLI (`fastapi dev`, `fastapi run`).
- The ASGI app is `app` in `app/main.py`, re-exported by the root `main.py`; `fastapi dev main.py` and `uvicorn main:app` both work as alternatives to `uv run main.py`.
- Version 1 endpoints live under the `/api/v1` prefix (`app/api/v1/router.py`). Keep new endpoints versioned, with route handlers in `app/api/v1/`, response models in `app/schemas/v1/` and business logic in `app/services/v1/`. The manual login helper runs with `uv run python -m app.worker.login`, and the seeder with `uv run python -m app.seed`.
