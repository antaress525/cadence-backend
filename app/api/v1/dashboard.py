"""Dashboard statistics endpoints (API v1)."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.core.database import SessionDep
from app.schemas.v1.dashboard import (
    DashboardStats,
    HeatmapCalendar,
    WeeklyTaskEvolution,
    WeeklyTaskShares,
)
from app.services.v1 import dashboard as dashboard_service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/stats")
def get_dashboard_stats(session: SessionDep) -> DashboardStats:
    return dashboard_service.get_dashboard_stats(session)


@router.get("/weekly-tasks")
def get_weekly_tasks(session: SessionDep) -> WeeklyTaskEvolution:
    """Successful tasks generated on each day of the current week (Mon-Sun)."""
    return dashboard_service.get_weekly_tasks(session)


@router.get("/weekly-shares")
def get_weekly_shares(session: SessionDep) -> WeeklyTaskShares:
    """Success and error shares among the tasks finished this week."""
    return dashboard_service.get_weekly_shares(session)


@router.get("/heatmap")
def get_heatmap_calendar(
    session: SessionDep,
    year: Annotated[int | None, Query(ge=2000, le=2100)] = None,
) -> HeatmapCalendar:
    """Successful articles per day for ``year`` (current year by default)."""
    return dashboard_service.get_heatmap_calendar(session, year)
