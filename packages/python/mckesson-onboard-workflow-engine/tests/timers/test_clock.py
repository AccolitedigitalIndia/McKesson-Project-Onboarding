"""Interval parsing and business-time arithmetic."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from workflow_engine.clock import IntervalError, add_working_time, due_at, parse_interval
from workflow_engine.snapshot.models import Calendar

# Monday to Friday 08:00-17:00 New York, Thanksgiving closed, the day after closes at noon.
CAL = Calendar(
    calendar="biz",
    time_zone="America/New_York",
    working_periods=[{"weekday": d, "opens": "08:00", "closes": "17:00"} for d in range(1, 6)],
    holidays=[
        {"date": "2026-11-26", "opens": None, "closes": None, "name": "Thanksgiving"},
        {"date": "2026-11-27", "opens": "08:00", "closes": "12:00", "name": "Day after"},
    ],
)


def ny(y: int, m: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    """A New York wall time (UTC-5 in winter, UTC-4 before 1 Nov 2026) as UTC."""
    from zoneinfo import ZoneInfo

    return datetime(y, m, d, h, mi, tzinfo=ZoneInfo("America/New_York")).astimezone(UTC)


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("10 days", 864000),
        ("1 day", 86400),
        ("1 day 16 hours", 86400 + 16 * 3600),
        ("00:30:00", 1800),
        ("1 day 02:00:00", 86400 + 7200),
        ("3 days", 259200),
        ("90 minutes", 5400),
    ],
)
def test_parse(text: str, seconds: int) -> None:
    assert parse_interval(text) == timedelta(seconds=seconds)


@pytest.mark.parametrize("text", ["", "soon", "1 mon", "2 years", "10 days later"])
def test_parse_refuses(text: str) -> None:
    with pytest.raises(IntervalError):
        parse_interval(text)


def test_wall_time_is_plain_addition() -> None:
    start = ny(2026, 12, 4, 9)
    assert due_at(start, "14 days", None) == start + timedelta(days=14)


def test_ten_working_days_skip_weekends() -> None:
    # Monday 7 Dec 09:00 + 10 working days = Monday 21 Dec 09:00
    assert due_at(ny(2026, 12, 7, 9), "10 days", CAL) == ny(2026, 12, 21, 9)


def test_working_days_skip_a_holiday() -> None:
    # Wednesday 25 Nov 10:00 + 1 working day: Thursday is closed, Friday opens 08:00-12:00
    assert due_at(ny(2026, 11, 25, 10), "1 day", CAL) == ny(2026, 11, 27, 10)


def test_start_outside_hours_moves_to_opening() -> None:
    # Saturday 5 Dec noon + 2 hours = Monday 7 Dec 10:00
    assert due_at(ny(2026, 12, 5, 12), "2 hours", CAL) == ny(2026, 12, 7, 10)


def test_hours_run_over_the_close() -> None:
    # Monday 16:00 + 2 hours: one hour left today, one the next morning
    assert due_at(ny(2026, 12, 7, 16), "2 hours", CAL) == ny(2026, 12, 8, 9)


def test_hours_use_the_half_day() -> None:
    # Friday 27 Nov 11:00 + 2 hours: one hour to noon, then Monday 08:00-09:00
    assert due_at(ny(2026, 11, 27, 11), "2 hours", CAL) == ny(2026, 11, 30, 9)


def test_day_then_hours() -> None:
    # Monday 9:00 + 1 day 2 hours = Tuesday 11:00
    assert due_at(ny(2026, 12, 7, 9), "1 day 2 hours", CAL) == ny(2026, 12, 8, 11)


def test_naive_start_is_refused() -> None:
    with pytest.raises(ValueError):
        add_working_time(datetime(2026, 12, 7, 9), timedelta(hours=1), CAL)


def test_calendar_with_no_working_period_is_refused() -> None:
    empty = Calendar(calendar="x", time_zone="UTC", working_periods=[], holidays=[])
    with pytest.raises(IntervalError):
        due_at(ny(2026, 12, 7, 9), "1 hour", empty)


# ----------------------------------------------------------- review fixes (PR 34)
def test_an_interval_may_have_commas_or_and_between_its_parts() -> None:
    assert parse_interval("1 day, 6 hours") == timedelta(days=1, hours=6)
    assert parse_interval("1 day and 6 hours") == timedelta(days=1, hours=6)
    assert parse_interval("0 days") == timedelta(0)
    assert parse_interval("2 hours, 30 minutes") == timedelta(hours=2, minutes=30)
    with pytest.raises(IntervalError):
        parse_interval("1 month")


def test_working_time_across_a_clock_change_is_counted_in_real_hours() -> None:
    """New York springs forward on 2026-03-08 (02:00 becomes 03:00). A calendar open all of that
    Sunday: two working hours from 01:00 EST end at 04:00 EDT (08:00 UTC), not at 03:00."""
    sunday = Calendar(
        calendar="always",
        time_zone="America/New_York",
        working_periods=[{"weekday": 7, "opens": "00:00", "closes": "23:59"}],
        holidays=[],
    )
    start = datetime(2026, 3, 8, 6, 0, tzinfo=UTC)  # 01:00 EST
    assert add_working_time(start, timedelta(hours=2), sunday) == datetime(
        2026, 3, 8, 8, 0, tzinfo=UTC
    )


def test_wall_time_is_added_in_real_time() -> None:
    from zoneinfo import ZoneInfo

    ny_zone = ZoneInfo("America/New_York")
    start = datetime(2026, 3, 8, 1, 0, tzinfo=ny_zone)  # 01:00 EST, an hour before the change
    assert due_at(start, "2 hours", None).astimezone(UTC) == datetime(2026, 3, 8, 8, 0, tzinfo=UTC)
