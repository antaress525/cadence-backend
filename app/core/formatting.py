"""Human-readable formatting helpers."""

from datetime import UTC, date, datetime, timedelta, tzinfo
from pathlib import PurePath
from typing import Annotated

from pydantic import PlainSerializer

_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

_WEEKDAYS = (
    "Mon",
    "Tue",
    "Wed",
    "Thu",
    "Fri",
    "Sat",
    "Sun",
)


def format_weekday(value: date) -> str:
    """Three-letter English day name ("Mon"), independent of the locale."""
    return _WEEKDAYS[value.weekday()]


def batch_display_name(file_name: str) -> str:
    """File name without its extension, first letter upper, rest lower."""
    stem = PurePath(file_name).stem
    return stem[:1].upper() + stem[1:].lower()


def _localize(value: datetime, tz: tzinfo | None) -> datetime:
    """Treat naive values as UTC, then convert them to the display timezone."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    if tz is None:
        return value.astimezone()
    return value.astimezone(tz)


def _absolute(moment: datetime) -> str:
    month = _MONTHS[moment.month - 1]
    return f"{moment.day} {month} {moment.year} at {moment:%H:%M}"


def format_datetime(
    value: datetime,
    *,
    now: datetime | None = None,
    tz: tzinfo | None = None,
) -> str:
    """Format a datetime for display in English.

    Recent values are relative ("5 minutes ago", "yesterday at 14:30"). Older
    values are absolute with an abbreviated month ("2 Dec 2025 at 14:30").
    Naive datetimes are treated as UTC and converted to ``tz`` (local time by
    default).
    """
    moment = _localize(value, tz)
    reference = _localize(now or datetime.now(UTC), tz)
    delta = reference - moment

    if delta < timedelta(0):
        return _absolute(moment)
    if delta < timedelta(minutes=1):
        return "just now"
    if delta < timedelta(hours=1):
        minutes = int(delta.total_seconds() // 60)
        unit = "minute" if minutes == 1 else "minutes"
        return f"{minutes} {unit} ago"
    if delta < timedelta(hours=24):
        hours = int(delta.total_seconds() // 3600)
        unit = "hour" if hours == 1 else "hours"
        return f"{hours} {unit} ago"
    if moment.date() == (reference - timedelta(days=1)).date():
        return f"yesterday at {moment:%H:%M}"
    if delta < timedelta(days=7):
        days = delta.days
        unit = "day" if days == 1 else "days"
        return f"{days} {unit} ago"
    return _absolute(moment)


def _format_optional(value: datetime | None) -> str | None:
    if value is None:
        return None
    return format_datetime(value)


HumanDateTime = Annotated[
    datetime,
    PlainSerializer(format_datetime, return_type=str),
]
HumanDateTimeOptional = Annotated[
    datetime | None,
    PlainSerializer(_format_optional, return_type=str | None),
]
