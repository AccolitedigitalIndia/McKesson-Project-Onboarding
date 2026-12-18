"""``schedule_event`` saves its row and hands the timer to the carrier, every time it runs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from app.carriers.fake import RecordingCarrier
from app.executor.base import OutboxItem, SendContext
from app.executor.senders.schedule_event import ScheduleEventPayload, ScheduleEventSender
from app.executor.services import ExecutorServices

CASE = uuid.UUID("22222222-2222-2222-2222-222222222222")
DUE = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)


class _Result:
    def __init__(self, new: bool) -> None:
        self._new = new

    def first(self) -> tuple[Any, ...] | None:
        return (uuid.uuid4(),) if self._new else None


class _FakeSession:
    """Stands in for the transaction: the row exists after the first INSERT."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    async def execute(self, statement: Any, params: dict[str, Any]) -> _Result:
        if any(r["key"] == params["key"] for r in self.rows):
            return _Result(new=False)  # ON CONFLICT (dedupe_key) DO NOTHING
        self.rows.append(params)
        return _Result(new=True)


def _context(session: _FakeSession, carrier: RecordingCarrier, key: str = "key-1") -> SendContext:
    item = OutboxItem(
        uid=uuid.uuid4(),
        tenant_uid=uuid.uuid4(),
        onboarding_case_uid=CASE,
        workflow_step_instance_uid=None,
        action_type="schedule_event",
        payload={},
        retry_count=0,
        idempotency_key=key,
    )
    return SendContext(
        session=session,  # type: ignore[arg-type]
        item=item,
        services=ExecutorServices(timers=carrier),
    )


def _sender() -> ScheduleEventSender:
    return ScheduleEventSender(
        ScheduleEventPayload(event_type="workflow.timer.s02_reminder.due", due_at=DUE)
    )


async def test_sending_saves_the_row_and_publishes_one_timer() -> None:
    session, carrier = _FakeSession(), RecordingCarrier()
    await _sender().send(_context(session, carrier))
    assert len(session.rows) == 1
    [timer] = carrier.scheduled
    assert timer.event_type == "workflow.timer.s02_reminder.due"
    assert timer.onboarding_case_uid == CASE
    assert timer.due_at == DUE


async def test_the_timer_carries_the_idempotency_key_as_its_dedupe_key() -> None:
    session, carrier = _FakeSession(), RecordingCarrier()
    await _sender().send(_context(session, carrier, key="outbox-key-9"))
    assert carrier.scheduled[0].dedupe_key == "outbox-key-9"


async def test_a_retry_after_a_failed_publish_publishes_again_though_the_row_exists() -> None:
    session, carrier = _FakeSession(), RecordingCarrier()
    carrier.fail_next = RuntimeError("service bus down")
    with pytest.raises(RuntimeError):
        await _sender().send(_context(session, carrier))
    assert carrier.scheduled == []
    await _sender().send(_context(session, carrier))  # the executor retries the same row
    assert len(session.rows) == 1  # still one row
    assert len(carrier.scheduled) == 1  # and now one timer


async def test_a_publish_that_hangs_is_cut_short_and_left_to_the_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The publish runs inside the executor's transaction: a slow Service Bus must not hold the
    connection for the whole send timeout."""
    import asyncio

    from app.executor.senders import schedule_event

    class HangingCarrier(RecordingCarrier):
        async def schedule(self, timer: Any) -> None:
            await asyncio.sleep(30)

    monkeypatch.setattr(schedule_event, "PUBLISH_TIMEOUT_SECONDS", 0.05)
    with pytest.raises(TimeoutError):
        await _sender().send(_context(_FakeSession(), HangingCarrier()))


def test_a_due_time_without_a_timezone_is_refused() -> None:
    """Service Bus would read a naive time in some zone of its own: refuse it before sending."""
    with pytest.raises(ValueError, match="timezone"):
        ScheduleEventPayload(
            event_type="workflow.timer.s02_reminder.due", due_at=datetime(2026, 12, 20, 9, 0)
        )


def test_the_engines_due_time_is_accepted() -> None:
    """``workflow_engine`` writes ``due.isoformat()`` of an aware time (timers.py): offset kept."""
    payload = ScheduleEventPayload(
        event_type="workflow.timer.s02_reminder.due",
        due_at="2026-12-20T09:00:00+00:00",  # type: ignore[arg-type]
    )
    assert payload.due_at.utcoffset() is not None


def test_a_due_time_string_without_an_offset_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone"):
        ScheduleEventPayload(
            event_type="workflow.timer.s02_reminder.due",
            due_at="2026-12-20T09:00:00",  # type: ignore[arg-type]
        )
