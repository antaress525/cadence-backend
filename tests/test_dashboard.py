"""Tests for the dashboard statistics endpoint."""

from calendar import isleap
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models import (
    ArticleResponse,
    ArticleTask,
    GenerationBatch,
    TaskStatus,
)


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

    response = client.get("/api/v1/dashboard/stats")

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

    response = client.get("/api/v1/dashboard/stats")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_tasks"] == {"value": 2, "evolution": None}
    assert payload["successful_tasks"] == {"value": 1, "evolution": None}
    assert payload["failed_tasks"] == {"value": 1, "evolution": None}
    assert payload["average_tasks_per_batch"] == 2.0
    assert len(payload["monthly_tasks"]) == 12


def test_dashboard_stats_on_empty_database(client: TestClient) -> None:
    response = client.get("/api/v1/dashboard/stats")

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

    response = client.get("/api/v1/dashboard/stats")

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


def _current_week_start() -> datetime:
    now = datetime.now(UTC)
    monday = now - timedelta(days=now.weekday())
    return monday.replace(hour=12, minute=0, second=0, microsecond=0)


def test_weekly_tasks_lists_successes_per_english_day(
    session: Session, client: TestClient
) -> None:
    monday = _current_week_start()

    _add_batch(
        session,
        [
            (TaskStatus.SUCCESS, monday),
            (TaskStatus.SUCCESS, monday),
            (TaskStatus.ERROR, monday),
            (TaskStatus.RUNNING, monday),
            (TaskStatus.SUCCESS, monday + timedelta(days=2)),
            (TaskStatus.SUCCESS, monday - timedelta(days=1)),
        ],
        created_at=monday,
    )

    response = client.get("/api/v1/dashboard/weekly-tasks")

    assert response.status_code == 200
    payload = response.json()
    assert payload["week_start"] == monday.date().isoformat()
    assert (
        payload["week_end"] == (monday + timedelta(days=6)).date().isoformat()
    )
    assert payload["days"] == [
        {"date": "Mon", "success": 2},
        {"date": "Tue", "success": 0},
        {"date": "Wed", "success": 1},
        {"date": "Thu", "success": 0},
        {"date": "Fri", "success": 0},
        {"date": "Sat", "success": 0},
        {"date": "Sun", "success": 0},
    ]


def test_weekly_tasks_on_empty_database(client: TestClient) -> None:
    response = client.get("/api/v1/dashboard/weekly-tasks")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["days"]) == 7
    assert all(day["success"] == 0 for day in payload["days"])


def test_weekly_shares_of_finished_tasks(
    session: Session, client: TestClient
) -> None:
    monday = _current_week_start()

    _add_batch(
        session,
        [
            (TaskStatus.SUCCESS, monday),
            (TaskStatus.SUCCESS, monday + timedelta(days=1)),
            (TaskStatus.SUCCESS, monday + timedelta(days=3)),
            (TaskStatus.ERROR, monday + timedelta(days=4)),
            (TaskStatus.QUEUED, monday),
            (TaskStatus.ERROR, monday - timedelta(days=1)),
        ],
        created_at=monday,
    )

    response = client.get("/api/v1/dashboard/weekly-shares")

    assert response.status_code == 200
    assert response.json() == {
        "week_start": monday.date().isoformat(),
        "week_end": (monday + timedelta(days=6)).date().isoformat(),
        "total": 4,
        "success": 3,
        "error": 1,
        "success_share": 75.0,
        "error_share": 25.0,
    }


def test_weekly_shares_on_empty_database(client: TestClient) -> None:
    response = client.get("/api/v1/dashboard/weekly-shares")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 0
    assert payload["success_share"] == 0.0
    assert payload["error_share"] == 0.0


def test_heatmap_lists_every_day_of_the_year(
    session: Session, client: TestClient
) -> None:
    year = datetime.now(UTC).year
    busy_day = datetime(year, 1, 2, 9, tzinfo=UTC)
    quiet_day = datetime(year, 1, 4, 18, tzinfo=UTC)

    _add_batch(
        session,
        [
            (TaskStatus.SUCCESS, busy_day),
            (TaskStatus.SUCCESS, busy_day),
            (TaskStatus.SUCCESS, busy_day),
            (TaskStatus.SUCCESS, busy_day),
            (TaskStatus.ERROR, busy_day),
            (TaskStatus.SUCCESS, quiet_day),
            (TaskStatus.ERROR, quiet_day),
            (TaskStatus.QUEUED, quiet_day),
            # Another year must not leak into the calendar.
            (TaskStatus.SUCCESS, datetime(year - 1, 1, 2, tzinfo=UTC)),
        ],
        created_at=busy_day,
    )

    response = client.get("/api/v1/dashboard/heatmap")

    assert response.status_code == 200
    payload = response.json()
    assert payload["year"] == year
    assert payload["start_date"] == f"{year}-01-01"
    assert payload["end_date"] == f"{year}-12-31"
    assert payload["max_success"] == 4
    assert payload["total_success"] == 5
    assert payload["total_error"] == 2
    assert len(payload["days"]) == (366 if isleap(year) else 365)

    days = {day["date"]: day for day in payload["days"]}
    assert days[f"{year}-01-02"] == {
        "date": f"{year}-01-02",
        "success": 4,
        "error": 1,
        "total": 5,
        "level": 4,
    }
    assert days[f"{year}-01-03"] == {
        "date": f"{year}-01-03",
        "success": 0,
        "error": 0,
        "total": 0,
        "level": 0,
    }
    assert days[f"{year}-01-04"] == {
        "date": f"{year}-01-04",
        "success": 1,
        "error": 1,
        "total": 2,
        "level": 1,
    }


def test_heatmap_accepts_a_year_parameter(
    session: Session, client: TestClient
) -> None:
    year = datetime.now(UTC).year - 1
    moment = datetime(year, 6, 15, 12, tzinfo=UTC)

    _add_batch(
        session,
        [(TaskStatus.SUCCESS, moment)],
        created_at=moment,
    )

    response = client.get(f"/api/v1/dashboard/heatmap?year={year}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["year"] == year
    assert payload["start_date"] == f"{year}-01-01"
    assert payload["end_date"] == f"{year}-12-31"
    assert payload["max_success"] == 1
    assert payload["total_success"] == 1
    assert payload["total_error"] == 0

    days = {day["date"]: day for day in payload["days"]}
    assert days[f"{year}-06-15"]["success"] == 1
    assert days[f"{year}-06-15"]["level"] == 4
    assert days[f"{year}-06-16"]["level"] == 0


def test_heatmap_on_empty_database(client: TestClient) -> None:
    response = client.get("/api/v1/dashboard/heatmap")

    assert response.status_code == 200
    payload = response.json()
    assert payload["max_success"] == 0
    assert payload["total_success"] == 0
    assert payload["total_error"] == 0
    assert all(day["level"] == 0 for day in payload["days"])


def test_heatmap_rejects_an_out_of_range_year(client: TestClient) -> None:
    response = client.get("/api/v1/dashboard/heatmap?year=1800")

    assert response.status_code == 422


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
