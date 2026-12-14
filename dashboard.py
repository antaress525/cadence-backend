"""Aggregated statistics for the dashboard."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, cast

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import extract, func
from sqlmodel import Session, col, select

from database import SessionDep
from formatting import format_weekday
from models import ArticleTask, GenerationBatch, TaskStatus

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

# Tasks are "done" once they reach one of these final statuses.
FINAL_STATUSES = (TaskStatus.SUCCESS, TaskStatus.ERROR)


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


class DailyTaskCounts(BaseModel):
    """Successful task count for one day of the current week."""

    date: str
    success: int


class WeeklyTaskEvolution(BaseModel):
    """Successful articles generated on each day of the current week."""

    week_start: date
    week_end: date
    days: list[DailyTaskCounts]


class WeeklyTaskShares(BaseModel):
    """Share of successful and failed tasks over the current week."""

    week_start: date
    week_end: date
    total: int
    success: int
    error: int
    success_share: float
    error_share: float


class HeatmapDay(BaseModel):
    """Activity of one UTC day in the heatmap calendar."""

    date: date
    success: int
    error: int
    total: int
    level: int


class HeatmapCalendar(BaseModel):
    """Daily activity for one year, ready to render as a calendar heatmap."""

    year: int
    start_date: date
    end_date: date
    max_success: int
    total_success: int
    total_error: int
    days: list[HeatmapDay]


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


def _share(count: int, total: int) -> float:
    """Percentage of ``total`` represented by ``count``, rounded to 1 digit."""
    return round(count / total * 100, 1) if total else 0.0


def _heatmap_level(count: int, maximum: int) -> int:
    """Intensity from 0 (no activity) to 4, relative to the yearly maximum."""
    if count <= 0 or maximum <= 0:
        return 0
    ratio = count / maximum
    if ratio <= 0.25:
        return 1
    if ratio <= 0.5:
        return 2
    if ratio <= 0.75:
        return 3
    return 4


def _finished_by_day(
    session: Session, start: datetime, end: datetime
) -> dict[date, dict[TaskStatus, int]]:
    """SUCCESS and ERROR counts per UTC day for ``start <= updated_at < end``."""
    statement = select(ArticleTask.updated_at, ArticleTask.status).where(
        ArticleTask.updated_at >= start,
        ArticleTask.updated_at < end,
        col(ArticleTask.status).in_(FINAL_STATUSES),
    )

    counts: dict[date, dict[TaskStatus, int]] = {}
    for updated_at, status in session.exec(statement).all():
        # Databases usually store UTC without tzinfo.
        moment = (
            updated_at
            if updated_at.tzinfo is not None
            else updated_at.replace(tzinfo=UTC)
        )
        status = cast(TaskStatus, status)
        day_counts = counts.setdefault(moment.astimezone(UTC).date(), {})
        day_counts[status] = day_counts.get(status, 0) + 1
    return counts


def _week_bounds() -> tuple[datetime, datetime]:
    """Monday 00:00 UTC of the current week and the following Monday."""
    start = _week_start(datetime.now(UTC))
    return start, start + timedelta(days=7)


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


@router.get("/weekly-tasks")
def get_weekly_tasks(session: SessionDep) -> WeeklyTaskEvolution:
    """Successful tasks generated on each day of the current week (Mon-Sun)."""
    start, end = _week_bounds()
    counts = _finished_by_day(session, start, end)
    first_day = start.date()

    days: list[DailyTaskCounts] = []
    for offset in range(7):
        day = first_day + timedelta(days=offset)
        status_counts = counts.get(day, {})
        days.append(
            DailyTaskCounts(
                date=format_weekday(day),
                success=status_counts.get(TaskStatus.SUCCESS, 0),
            )
        )

    return WeeklyTaskEvolution(
        week_start=first_day,
        week_end=first_day + timedelta(days=6),
        days=days,
    )


@router.get("/weekly-shares")
def get_weekly_shares(session: SessionDep) -> WeeklyTaskShares:
    """Success and error shares among the tasks finished this week."""
    start, end = _week_bounds()
    counts = _finished_by_day(session, start, end)

    success = sum(day.get(TaskStatus.SUCCESS, 0) for day in counts.values())
    error = sum(day.get(TaskStatus.ERROR, 0) for day in counts.values())
    total = success + error

    return WeeklyTaskShares(
        week_start=start.date(),
        week_end=(end - timedelta(days=1)).date(),
        total=total,
        success=success,
        error=error,
        success_share=_share(success, total),
        error_share=_share(error, total),
    )


@router.get("/heatmap")
def get_heatmap_calendar(
    session: SessionDep,
    year: Annotated[int | None, Query(ge=2000, le=2100)] = None,
) -> HeatmapCalendar:
    """Successful articles per day for ``year`` (current year by default).

    Every day of the year is returned, including days without activity, so the
    front-end can render a complete calendar without filling gaps itself. The
    intensity ``level`` (0-4) is relative to the busiest day of the year and is
    based on the number of successful articles.
    """
    target_year = year if year is not None else datetime.now(UTC).year
    start = datetime(target_year, 1, 1, tzinfo=UTC)
    end = datetime(target_year + 1, 1, 1, tzinfo=UTC)
    counts = _finished_by_day(session, start, end)
    max_success = max(
        (day.get(TaskStatus.SUCCESS, 0) for day in counts.values()), default=0
    )

    days: list[HeatmapDay] = []
    total_success = 0
    total_error = 0
    current = start.date()
    last_day = (end - timedelta(days=1)).date()
    while current <= last_day:
        day_counts = counts.get(current, {})
        success = day_counts.get(TaskStatus.SUCCESS, 0)
        error = day_counts.get(TaskStatus.ERROR, 0)
        total_success += success
        total_error += error
        days.append(
            HeatmapDay(
                date=current,
                success=success,
                error=error,
                total=success + error,
                level=_heatmap_level(success, max_success),
            )
        )
        current += timedelta(days=1)

    return HeatmapCalendar(
        year=target_year,
        start_date=start.date(),
        end_date=last_day,
        max_success=max_success,
        total_success=total_success,
        total_error=total_error,
        days=days,
    )
