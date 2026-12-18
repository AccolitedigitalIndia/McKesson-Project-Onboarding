"""When the department lead is alerted about a task nobody has taken (``app.task_types``)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from workflow_engine.snapshot.models import Calendar

from app.task_types import TaskType, next_alert_at

# Monday to Friday, 08:00 to 17:00 New York time
CALENDAR = Calendar.model_validate(
    {
        "calendar": "mckesson_business",
        "time_zone": "America/New_York",
        "working_periods": [
            {"weekday": d, "opens": "08:00:00", "closes": "17:00:00"} for d in range(1, 6)
        ],
        "holidays": [],
    }
)


def kind(minutes: int = 240, repeat: int = 480, business: bool = True) -> TaskType:
    return TaskType(
        "credit_review", "Credit review", "credit", None, minutes, repeat, business, True
    )


def test_wall_time_adds_the_minutes_as_they_are() -> None:
    created = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    assert next_alert_at(created, None, kind(business=False), CALENDAR) == created + timedelta(
        hours=4
    )


def test_business_time_skips_the_night() -> None:
    # Friday 2026-12-18 15:00 New York (20:00 UTC) + 4 business hours: 2 hours that day, 2 on Monday
    created = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)
    due = next_alert_at(created, None, kind(), CALENDAR)
    assert due == datetime(2026, 12, 21, 15, 0, tzinfo=UTC)  # Monday 10:00 New York


def test_a_repeat_counts_from_the_last_alert_not_from_the_creation() -> None:
    created = datetime(2026, 12, 14, 14, 0, tzinfo=UTC)
    last = datetime(2026, 12, 15, 14, 0, tzinfo=UTC)
    due = next_alert_at(created, last, kind(minutes=60, repeat=120, business=False), CALENDAR)
    assert due == last + timedelta(hours=2)


def test_without_a_calendar_business_hours_fall_back_to_wall_time() -> None:
    created = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)
    assert next_alert_at(created, None, kind(), None) == created + timedelta(hours=4)
