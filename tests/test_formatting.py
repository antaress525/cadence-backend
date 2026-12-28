"""Tests for human-readable date formatting."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from app.core.formatting import format_datetime, format_weekday

MONTHS = [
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
]


@pytest.mark.parametrize(("month", "label"), list(enumerate(MONTHS, start=1)))
def test_absolute_format_uses_abbreviated_english_month(
    month: int, label: str
) -> None:
    value = datetime(2025, month, 2, 14, 30, tzinfo=UTC)
    now = datetime(2026, 1, 1, tzinfo=UTC)

    assert format_datetime(value, now=now, tz=UTC) == (
        f"2 {label} 2025 at 14:30"
    )


def test_naive_datetime_is_treated_as_utc() -> None:
    value = datetime(2025, 12, 2, 14, 30)
    now = datetime(2026, 1, 1, tzinfo=UTC)

    assert format_datetime(value, now=now, tz=UTC) == "2 Dec 2025 at 14:30"


def test_aware_datetime_is_converted_to_display_timezone() -> None:
    value = datetime(2025, 12, 2, 14, 30, tzinfo=UTC)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    paris_summer = timezone(timedelta(hours=2))

    assert format_datetime(value, now=now, tz=paris_summer) == (
        "2 Dec 2025 at 16:30"
    )


@pytest.mark.parametrize(
    ("elapsed", "expected"),
    [
        (timedelta(seconds=30), "just now"),
        (timedelta(minutes=1), "1 minute ago"),
        (timedelta(minutes=20), "20 minutes ago"),
        (timedelta(hours=1), "1 hour ago"),
        (timedelta(hours=3), "3 hours ago"),
    ],
)
def test_recent_values_use_relative_format(
    elapsed: timedelta, expected: str
) -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)

    assert format_datetime(now - elapsed, now=now, tz=UTC) == expected


def test_yesterday_uses_relative_format() -> None:
    now = datetime(2026, 12, 3, 23, 0, tzinfo=UTC)
    value = now - timedelta(hours=37)

    assert format_datetime(value, now=now, tz=UTC) == "yesterday at 10:00"


def test_older_recent_days_use_relative_format() -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    value = now - timedelta(days=3)

    assert format_datetime(value, now=now, tz=UTC) == "3 days ago"


def test_future_values_use_absolute_format() -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    value = now + timedelta(days=2)

    assert format_datetime(value, now=now, tz=UTC) == "5 Dec 2026 at 12:00"


def test_format_weekday_returns_english_day_names() -> None:
    # 2026-12-14 is a Monday.
    days = [date(2026, 12, 14) + timedelta(days=offset) for offset in range(7)]

    assert [format_weekday(day) for day in days] == [
        "Mon",
        "Tue",
        "Wed",
        "Thu",
        "Fri",
        "Sat",
        "Sun",
    ]
