"""Dashboard response schemas (API v1)."""

from datetime import date

from pydantic import BaseModel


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
