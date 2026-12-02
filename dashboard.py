"""Aggregated statistics for the dashboard."""

from datetime import UTC, datetime, timedelta
from typing import cast

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import extract, func
from sqlmodel import Session, col, select

from database import SessionDep
from models import ArticleTask, GenerationBatch, TaskStatus

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


class DashboardMetric(BaseModel):
    """A weekly value and its evolution versus the previous week."""

    value: int
    evolution: float | None


class MonthlyTaskCounts(BaseModel):
    """Task counts for one month of the current year."""

    month: str
    total: int
    success: int
    error: int


class DashboardStats(BaseModel):
    total_tasks: DashboardMetric
    successful_tasks: DashboardMetric
    failed_tasks: DashboardMetric
    average_tasks_per_batch: float
    monthly_tasks: list[MonthlyTaskCounts]


def _week_start(moment: datetime) -> datetime:
    """Monday 00:00 UTC of the week containing ``moment``."""
    monday = moment - timedelta(days=moment.weekday())
    return monday.replace(hour=0, minute=0, second=0, microsecond=0)


def _count_by_status(
    session: Session,
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[TaskStatus, int]:
    statement = select(ArticleTask.status, func.count()).group_by(
        ArticleTask.status
    )
    if start is not None:
        # updated_at marks when the task reached its current status.
        statement = statement.where(ArticleTask.updated_at >= start)
    if end is not None:
        statement = statement.where(ArticleTask.updated_at < end)

    return {
        cast(TaskStatus, status): count
        for status, count in session.exec(statement).all()
    }


def _evolution(current: int, previous: int) -> float | None:
    """Percentage change versus the previous week, or ``None`` from zero."""
    if previous == 0:
        return 0.0 if current == 0 else None
    return round((current - previous) / previous * 100, 1)


def _metric(current: int, previous: int) -> DashboardMetric:
    return DashboardMetric(
        value=current,
        evolution=_evolution(current, previous),
    )


def _monthly_counts(session: Session, year: int) -> list[MonthlyTaskCounts]:
    """Total, success and error counts for each month of ``year``."""
    start = datetime(year, 1, 1, tzinfo=UTC)
    end = datetime(year + 1, 1, 1, tzinfo=UTC)
    month = extract("month", col(ArticleTask.updated_at))
    statement = (
        select(month, ArticleTask.status, func.count())
        .where(ArticleTask.updated_at >= start, ArticleTask.updated_at < end)
        .group_by(month, ArticleTask.status)
    )

    counts: dict[int, dict[TaskStatus, int]] = {}
    for month_number, status, count in session.exec(statement).all():
        counts.setdefault(month_number, {})[cast(TaskStatus, status)] = count

    series: list[MonthlyTaskCounts] = []
    for month_number in range(1, 13):
        month_key = f"{year}-{month_number:02d}"
        status_counts = counts.get(month_number, {})
        series.append(
            MonthlyTaskCounts(
                month=month_key,
                total=sum(status_counts.values()),
                success=status_counts.get(TaskStatus.SUCCESS, 0),
                error=status_counts.get(TaskStatus.ERROR, 0),
            )
        )
    return series


@router.get("/stats")
def get_dashboard_stats(session: SessionDep) -> DashboardStats:
    now = datetime.now(UTC)
    current_start = _week_start(now)
    previous_start = current_start - timedelta(days=7)

    totals = _count_by_status(session)
    current_counts = _count_by_status(session, current_start)
    previous_counts = _count_by_status(session, previous_start, current_start)

    def current(status: TaskStatus) -> int:
        return current_counts.get(status, 0)

    def previous(status: TaskStatus) -> int:
        return previous_counts.get(status, 0)

    total_tasks = sum(totals.values())
    batch_count = session.exec(
        select(func.count()).select_from(GenerationBatch)
    ).one()
    average_tasks_per_batch = (
        round(total_tasks / batch_count, 2) if batch_count else 0.0
    )

    return DashboardStats(
        total_tasks=_metric(
            sum(current_counts.values()), sum(previous_counts.values())
        ),
        successful_tasks=_metric(
            current(TaskStatus.SUCCESS), previous(TaskStatus.SUCCESS)
        ),
        failed_tasks=_metric(
            current(TaskStatus.ERROR), previous(TaskStatus.ERROR)
        ),
        average_tasks_per_batch=average_tasks_per_batch,
        monthly_tasks=_monthly_counts(session, now.year),
    )
