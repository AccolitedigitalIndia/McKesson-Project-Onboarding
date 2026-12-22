"""The pure rules of the edge of Step 1 (MPL-1067): the clock summary and which values are shown."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.case_boundaries import ClockEvent, clock_summary, shown_value

T0 = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)


def ev(effect: str, minutes: int, milestone: str = "m") -> ClockEvent:
    return ClockEvent(milestone=milestone, effect=effect, at=T0 + timedelta(minutes=minutes))


def test_a_clock_that_never_started() -> None:
    detail = clock_summary([], T0)
    assert detail.state == "not_started"
    assert detail.started_at is None
    assert detail.waited_seconds == 0
    assert detail.active_seconds == 0


def test_a_running_clock_counts_up_to_now() -> None:
    detail = clock_summary([ev("start", 0)], T0 + timedelta(minutes=30))
    assert detail.state == "running"
    assert detail.active_seconds == 30 * 60
    assert detail.waited_seconds == 0


def test_a_pause_and_resume_keeps_the_waiting_visible() -> None:
    events = [ev("start", 0), ev("pause", 10), ev("start", 40), ev("stop", 60)]
    detail = clock_summary(events, T0 + timedelta(hours=5))
    assert detail.state == "stopped"
    assert detail.waited_seconds == 30 * 60
    assert detail.active_seconds == 30 * 60  # 60 minutes in all, 30 of them waiting
    assert detail.stopped_at == T0 + timedelta(minutes=60)


def test_a_pause_still_open_counts_up_to_now() -> None:
    detail = clock_summary([ev("start", 0), ev("pause", 10)], T0 + timedelta(minutes=25))
    assert detail.state == "paused"
    assert detail.waited_seconds == 15 * 60
    assert detail.active_seconds == 10 * 60


def test_stopping_a_paused_clock_ends_the_wait() -> None:
    detail = clock_summary(
        [ev("start", 0), ev("pause", 10), ev("stop", 30)], T0 + timedelta(hours=9)
    )
    assert detail.state == "stopped"
    assert detail.waited_seconds == 20 * 60
    assert detail.active_seconds == 10 * 60


def test_time_after_the_stop_is_not_counted() -> None:
    detail = clock_summary([ev("start", 0), ev("stop", 20)], T0 + timedelta(days=3))
    assert detail.active_seconds == 20 * 60


def test_a_second_start_while_running_changes_nothing() -> None:
    detail = clock_summary([ev("start", 0), ev("start", 5)], T0 + timedelta(minutes=10))
    assert detail.started_at == T0
    assert detail.active_seconds == 10 * 60


def test_a_pause_before_the_start_is_ignored() -> None:
    detail = clock_summary([ev("pause", 0), ev("start", 10)], T0 + timedelta(minutes=20))
    assert detail.state == "running"
    assert detail.waited_seconds == 0
    assert detail.active_seconds == 10 * 60


def test_numbers_and_yes_no_are_shown() -> None:
    assert shown_value("numeric", Decimal("60000.00")) == "60000"
    assert shown_value("numeric", Decimal("2.50")) == "2.5"
    assert shown_value("boolean", True) == "true"
    assert shown_value("boolean", False) == "false"


def test_text_codes_dates_and_json_are_never_shown() -> None:
    for kind in ("text", "code", "date", "json", "identifier"):
        assert shown_value(kind, "Dr. Patel, 12 Main St") is None


def test_no_value_is_shown_as_none() -> None:
    assert shown_value("numeric", None) is None


def test_events_after_the_stop_do_not_count() -> None:
    events = [ev("start", 0), ev("stop", 20), ev("pause", 30), ev("start", 50)]
    detail = clock_summary(events, T0 + timedelta(hours=2))
    assert detail.state == "stopped"
    assert detail.waited_seconds == 0
    assert detail.active_seconds == 20 * 60
