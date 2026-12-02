"""Tests for the dashboard statistics endpoint."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from database import get_db
from main import app
from models import ArticleResponse, ArticleTask, GenerationBatch, TaskStatus


@pytest.fixture
def engine() -> Iterator[Engine]:
    """Isolated in-memory database with SQLite foreign keys enabled."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    SQLModel.metadata.create_all(engine)
    try:
        yield engine
    finally:
        SQLModel.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """Session shared by the test and the request."""
    with Session(engine) as session:
        yield session


@pytest.fixture
def client(
    session: Session,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    def override_get_db() -> Iterator[Session]:
        yield session

    app.dependency_overrides[get_db] = override_get_db
    # Keep the lifespan's init_db() away from the real cadence.db.
    monkeypatch.setattr("database.engine", engine)
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def _add_batch(
    session: Session,
    tasks: list[tuple[TaskStatus, datetime]],
    *,
    created_at: datetime,
) -> GenerationBatch:
    batch = GenerationBatch(
        file_name="lot.xlsx",
        prompt_template="Rédige un article sur {theme}.",
        total_rows=len(tasks),
        created_at=created_at,
        updated_at=created_at,
    )
    session.add(batch)
    session.flush()
    assert batch.id is not None

    for row_index, (status, updated_at) in enumerate(tasks):
        session.add(
            ArticleTask(
                generation_batch_id=batch.id,
                row_index=row_index,
                theme=f"Thème {row_index}",
                status=status,
                created_at=updated_at,
                updated_at=updated_at,
            )
        )

    session.commit()
    return batch


def test_dashboard_stats_compares_current_and_previous_week(
    session: Session, client: TestClient
) -> None:
    now = datetime.now(UTC)
    last_week = now - timedelta(days=7)

    _add_batch(
        session,
        [
            (TaskStatus.SUCCESS, now),
            (TaskStatus.SUCCESS, now),
            (TaskStatus.ERROR, now),
        ],
        created_at=now,
    )
    _add_batch(
        session,
        [
            (TaskStatus.SUCCESS, last_week),
            (TaskStatus.SUCCESS, last_week),
            (TaskStatus.ERROR, last_week),
            (TaskStatus.ERROR, last_week),
            (TaskStatus.QUEUED, last_week),
        ],
        created_at=last_week,
    )

    response = client.get("/dashboard/stats")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_tasks"] == {"value": 3, "evolution": -40.0}
    assert payload["successful_tasks"] == {"value": 2, "evolution": 0.0}
    assert payload["failed_tasks"] == {"value": 1, "evolution": -50.0}
    assert payload["average_tasks_per_batch"] == 4.0
    assert len(payload["monthly_tasks"]) == 12


def test_dashboard_stats_without_previous_week(
    session: Session, client: TestClient
) -> None:
    now = datetime.now(UTC)
    _add_batch(
        session,
        [(TaskStatus.SUCCESS, now), (TaskStatus.ERROR, now)],
        created_at=now,
    )

    response = client.get("/dashboard/stats")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_tasks"] == {"value": 2, "evolution": None}
    assert payload["successful_tasks"] == {"value": 1, "evolution": None}
    assert payload["failed_tasks"] == {"value": 1, "evolution": None}
    assert payload["average_tasks_per_batch"] == 2.0
    assert len(payload["monthly_tasks"]) == 12


def test_dashboard_stats_on_empty_database(client: TestClient) -> None:
    response = client.get("/dashboard/stats")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_tasks"] == {"value": 0, "evolution": 0.0}
    assert payload["successful_tasks"] == {"value": 0, "evolution": 0.0}
    assert payload["failed_tasks"] == {"value": 0, "evolution": 0.0}
    assert payload["average_tasks_per_batch"] == 0.0

    year = datetime.now(UTC).year
    assert payload["monthly_tasks"] == [
        {
            "month": f"{year}-{month:02d}",
            "total": 0,
            "success": 0,
            "error": 0,
        }
        for month in range(1, 13)
    ]


def test_dashboard_stats_monthly_series(
    session: Session, client: TestClient
) -> None:
    now = datetime.now(UTC)
    year = now.year
    january = datetime(year, 1, 15, tzinfo=UTC)
    previous_year = datetime(year - 1, 12, 15, tzinfo=UTC)

    _add_batch(
        session,
        [(TaskStatus.SUCCESS, january), (TaskStatus.ERROR, january)],
        created_at=january,
    )
    _add_batch(
        session,
        [(TaskStatus.SUCCESS, previous_year)],
        created_at=previous_year,
    )

    response = client.get("/dashboard/stats")

    assert response.status_code == 200
    monthly = response.json()["monthly_tasks"]
    assert len(monthly) == 12
    assert monthly[0] == {
        "month": f"{year}-01",
        "total": 2,
        "success": 1,
        "error": 1,
    }
    assert monthly[11] == {
        "month": f"{year}-12",
        "total": 0,
        "success": 0,
        "error": 0,
    }


def test_deleting_batch_cascades_tasks_and_responses(
    session: Session,
) -> None:
    now = datetime.now(UTC)
    batch = _add_batch(
        session,
        [(TaskStatus.SUCCESS, now)],
        created_at=now,
    )
    task = session.exec(select(ArticleTask)).one()
    assert task.id is not None
    session.add(ArticleResponse(article_task_id=task.id, content="Contenu"))
    session.commit()

    session.delete(batch)
    session.commit()

    assert session.exec(select(ArticleTask)).all() == []
    assert session.exec(select(ArticleResponse)).all() == []
