"""The timer carrier: how a scheduled event reaches the clock that will deliver it."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.carriers import NullCarrier, ScheduledTimer
from app.carriers.fake import RecordingCarrier
from app.executor.services import ExecutorServices


def _timer(key: str = "k1") -> ScheduledTimer:
    return ScheduledTimer(
        event_type="workflow.timer.s02_reminder.due",
        onboarding_case_uid=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        dedupe_key=key,
        due_at=datetime(2026, 12, 20, 9, 0, tzinfo=UTC),
    )


async def test_null_carrier_accepts_a_timer_and_does_nothing() -> None:
    assert await NullCarrier().schedule(_timer()) is None


async def test_recording_carrier_keeps_timers_in_order() -> None:
    carrier = RecordingCarrier()
    await carrier.schedule(_timer("a"))
    await carrier.schedule(_timer("b"))
    assert [t.dedupe_key for t in carrier.scheduled] == ["a", "b"]


async def test_recording_carrier_raises_the_error_it_was_told_to_once() -> None:
    carrier = RecordingCarrier()
    carrier.fail_next = RuntimeError("x")
    with pytest.raises(RuntimeError):
        await carrier.schedule(_timer("a"))
    await carrier.schedule(_timer("a"))
    assert [t.dedupe_key for t in carrier.scheduled] == ["a"]


def test_executor_services_default_to_the_null_carrier() -> None:
    assert isinstance(ExecutorServices().timers, NullCarrier)
