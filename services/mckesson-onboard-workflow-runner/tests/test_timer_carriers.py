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


# --- the Service Bus carrier and its settings --------------------------------------------------

import json  # noqa: E402
from typing import Any  # noqa: E402

from app.carriers.servicebus import ServiceBusCarrier  # noqa: E402
from app.config import get_settings  # noqa: E402


class _FakeSbSender:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, datetime]] = []
        self.error: Exception | None = None

    async def schedule_messages(self, message: Any, schedule_time_utc: datetime) -> list[int]:
        if self.error is not None:
            raise self.error
        self.calls.append((message, schedule_time_utc))
        return [1]


async def test_service_bus_carrier_schedules_one_message_at_the_due_time() -> None:
    sender = _FakeSbSender()
    timer = _timer("outbox-key-9")
    await ServiceBusCarrier(sender).schedule(timer)
    [(message, at)] = sender.calls
    assert at == timer.due_at
    assert message.message_id == "outbox-key-9"
    assert message.content_type == "application/json"
    body = json.loads(b"".join(message.body))
    assert body == {
        "event_type": "workflow.timer.s02_reminder.due",
        "onboarding_id": "11111111-1111-1111-1111-111111111111",
        "dedupe_key": "outbox-key-9",
    }


async def test_a_service_bus_error_is_raised_so_the_outbox_retries() -> None:
    sender = _FakeSbSender()
    sender.error = ConnectionError("down")
    with pytest.raises(ConnectionError):
        await ServiceBusCarrier(sender).schedule(_timer())


_BASE_ENV = {
    "DATABASE_URL": "postgresql://u:p@localhost/db",
    "WORKFLOW_RUNNER_TOKENS": json.dumps({"bff-internal": "a" * 24, "event-source": "b" * 24}),
}


def _env(monkeypatch: pytest.MonkeyPatch, **extra: str) -> None:
    for name in (
        "WORKER_TIMER_CARRIER",
        "WORKER_SERVICEBUS_NAMESPACE",
        "WORKER_SERVICEBUS_QUEUE",
        "WORKER_SERVICEBUS_CONNECTION_STRING",
        "ENVIRONMENT",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in {**_BASE_ENV, **extra}.items():
        monkeypatch.setenv(name, value)


def test_the_carrier_is_none_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch)
    assert get_settings().timer_carrier == "none"


def test_servicebus_carrier_without_a_queue_refuses_to_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _env(monkeypatch, WORKER_TIMER_CARRIER="servicebus", WORKER_SERVICEBUS_NAMESPACE="x.sb")
    with pytest.raises(RuntimeError, match="WORKER_SERVICEBUS_QUEUE"):
        get_settings()


def test_servicebus_carrier_without_a_namespace_or_local_string_refuses_to_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _env(monkeypatch, WORKER_TIMER_CARRIER="servicebus", WORKER_SERVICEBUS_QUEUE="timers")
    with pytest.raises(RuntimeError, match="WORKER_SERVICEBUS_NAMESPACE"):
        get_settings()


def test_a_connection_string_is_refused_outside_local(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(
        monkeypatch,
        WORKER_TIMER_CARRIER="servicebus",
        WORKER_SERVICEBUS_QUEUE="timers",
        WORKER_SERVICEBUS_CONNECTION_STRING="Endpoint=sb://x/;SharedAccessKey=k",
        ENVIRONMENT="dev",
    )
    with pytest.raises(RuntimeError, match="CONNECTION_STRING"):
        get_settings()


def test_a_connection_string_is_accepted_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(
        monkeypatch,
        WORKER_TIMER_CARRIER="servicebus",
        WORKER_SERVICEBUS_QUEUE="timers",
        WORKER_SERVICEBUS_CONNECTION_STRING="Endpoint=sb://x/;SharedAccessKey=k",
        ENVIRONMENT="local",
    )
    assert get_settings().timer_carrier == "servicebus"


def test_republishing_on_start_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch)
    assert get_settings().timer_republish_on_start is False


def test_republishing_on_start_can_be_switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(
        monkeypatch,
        WORKER_TIMER_CARRIER="servicebus",
        WORKER_SERVICEBUS_NAMESPACE="x.sb",
        WORKER_SERVICEBUS_QUEUE="timers",
        WORKER_TIMER_REPUBLISH_ON_START="true",
    )
    assert get_settings().timer_republish_on_start is True


def test_republishing_without_the_service_bus_carrier_refuses_to_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The flag does nothing without the carrier: a forgotten carrier must not look like success."""
    _env(monkeypatch, WORKER_TIMER_REPUBLISH_ON_START="true")
    with pytest.raises(RuntimeError, match="WORKER_TIMER_CARRIER=servicebus"):
        get_settings()


async def test_a_long_dedupe_key_is_published_under_a_short_message_id() -> None:
    """Service Bus caps a message id at 128 characters and the listener adds ``:retryNN``: a key
    of 200 characters (a long clock name makes one) is hashed for the id and kept whole in the
    body, which is what the runner's door counts."""
    sender = _FakeSbSender()
    long_key = "11111111-1111-1111-1111-111111111111:clock:" + "n" * 90 + ":20261216T091500Z:due"
    assert len(long_key) > 128
    await ServiceBusCarrier(sender).schedule(_timer(long_key))
    await ServiceBusCarrier(sender).schedule(_timer(long_key))  # the same timer again
    [(first, _), (second, _)] = sender.calls
    assert first.message_id == second.message_id, "the same key gives the same id"
    assert first.message_id.startswith("sha256:") and len(first.message_id) + len(":retry20") <= 128
    assert json.loads(b"".join(first.body))["dedupe_key"] == long_key


async def test_a_key_that_fits_is_the_message_id_as_it_is() -> None:
    sender = _FakeSbSender()
    await ServiceBusCarrier(sender).schedule(_timer("k" * 120))
    [(message, _)] = sender.calls
    assert message.message_id == "k" * 120
