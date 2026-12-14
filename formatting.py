"""Human-readable date formatting helpers."""

from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Annotated

from pydantic import PlainSerializer

_MONTHS = (
    "janv.",
    "févr.",
    "mars",
    "avr.",
    "mai",
    "juin",
    "juil.",
    "août",
    "sept.",
    "oct.",
    "nov.",
    "déc.",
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


def _localize(value: datetime, tz: tzinfo | None) -> datetime:
    """Treat naive values as UTC, then convert them to the display timezone."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    if tz is None:
        return value.astimezone()
    return value.astimezone(tz)


def _absolute(moment: datetime) -> str:
    month = _MONTHS[moment.month - 1]
    return f"{moment.day} {month} {moment.year} à {moment:%H:%M}"


def format_datetime(
    value: datetime,
    *,
    now: datetime | None = None,
    tz: tzinfo | None = None,
) -> str:
    """Format a datetime for display in French.

    Recent values are relative ("il y a 5 minutes", "hier à 14:30"). Older
    values are absolute with an abbreviated month ("2 déc. 2025 à 14:30").
    Naive datetimes are treated as UTC and converted to ``tz`` (local time by
    default).
    """
    moment = _localize(value, tz)
    reference = _localize(now or datetime.now(UTC), tz)
    delta = reference - moment

    if delta < timedelta(0):
        return _absolute(moment)
    if delta < timedelta(minutes=1):
        return "à l'instant"
    if delta < timedelta(hours=1):
        minutes = int(delta.total_seconds() // 60)
        unit = "minute" if minutes == 1 else "minutes"
        return f"il y a {minutes} {unit}"
    if delta < timedelta(hours=24):
        hours = int(delta.total_seconds() // 3600)
        unit = "heure" if hours == 1 else "heures"
        return f"il y a {hours} {unit}"
    if moment.date() == (reference - timedelta(days=1)).date():
        return f"hier à {moment:%H:%M}"
    if delta < timedelta(days=7):
        days = delta.days
        unit = "jour" if days == 1 else "jours"
        return f"il y a {days} {unit}"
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
