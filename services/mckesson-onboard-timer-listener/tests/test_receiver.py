from __future__ import annotations

import asyncio
import json
from typing import Any

from app.handler import Outcome
from app.receiver import MAX_RETRIES, retry_delay, run_receiver


class _Msg:
    def __init__(self, body: bytes, props: dict[Any, Any] | None = None) -> None:
        self.body = iter([body])  # the SDK gives the body as an iterable of byte chunks
        self.message_id = "k"
        self.application_properties = props


class _FakeReceiver:
    def __init__(self, batches: list[list[_Msg]]) -> None:
        self.batches = batches
        self.calls: list[tuple[str, Any]] = []
        self.asked: list[dict[str, Any]] = []
        self.fail_settle: set[str] = set()

    async def receive_messages(self, **kwargs: Any) -> list[_Msg]:
        self.asked.append(kwargs)
        return self.batches.pop(0) if self.batches else []

    async def complete_message(self, m: _Msg) -> None:
        self.calls.append(("complete", m))

    async def abandon_message(self, m: _Msg) -> None:
        self.calls.append(("abandon", m))

    async def dead_letter_message(self, m: _Msg, **kw: Any) -> None:
        if "dead_letter" in self.fail_settle:
            raise RuntimeError("lock lost")
        self.calls.append(("dead_letter", m))


def _msg(**over: str) -> _Msg:
    body = {"event_type": "e", "onboarding_id": "o", "dedupe_key": "k", **over}
    return _Msg(json.dumps(body).encode())


async def _run(receiver: _FakeReceiver, outcomes: list[Outcome]) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    stop = asyncio.Event()

    async def handle(body: Any) -> Outcome:
        seen.append(body)
        if len(seen) >= len(outcomes):
            stop.set()
        return outcomes[len(seen) - 1]

    await asyncio.wait_for(run_receiver(receiver, handle, stop, idle_seconds=0.01), 2)
    return seen


async def test_each_outcome_settles_the_message_its_own_way() -> None:
    a, b, c = _msg(dedupe_key="a"), _msg(dedupe_key="b"), _msg(dedupe_key="c")
    receiver = _FakeReceiver([[a, b, c]])
    await _run(receiver, ["complete", "retry", "dead_letter"])
    assert [(kind, m) for kind, m in receiver.calls] == [
        ("complete", a),
        ("abandon", b),
        ("dead_letter", c),
    ]


async def test_a_body_that_is_not_json_is_dead_lettered_and_the_handler_is_not_called() -> None:
    bad, good = _Msg(b"{not json"), _msg()
    receiver = _FakeReceiver([[bad, good]])
    seen = await _run(receiver, ["complete"])
    assert len(seen) == 1  # only the good one reached the handler
    assert [kind for kind, _ in receiver.calls] == ["dead_letter", "complete"]


async def test_an_error_in_the_handler_abandons_the_message_and_the_loop_goes_on() -> None:
    receiver = _FakeReceiver([[_msg(), _msg()]])
    stop = asyncio.Event()
    calls = 0

    async def handle(body: Any) -> Outcome:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("boom")
        stop.set()
        return "complete"

    await asyncio.wait_for(run_receiver(receiver, handle, stop, idle_seconds=0.01), 2)
    assert [kind for kind, _ in receiver.calls] == ["abandon", "complete"]


async def test_the_receiver_takes_one_message_at_a_time_so_no_lock_runs_out() -> None:
    receiver = _FakeReceiver([[_msg()]])
    await _run(receiver, ["complete"])
    assert receiver.asked[0]["max_message_count"] == 1


async def test_a_body_that_is_not_bytes_is_dead_lettered_and_the_loop_goes_on() -> None:
    odd = _Msg(b"x")
    odd.body = iter([{"amqp": "value"}])  # an AMQP value body, not a data body
    receiver = _FakeReceiver([[odd], [_msg()]])
    seen = await _run(receiver, ["complete"])
    assert len(seen) == 1
    assert [kind for kind, _ in receiver.calls] == ["dead_letter", "complete"]


async def test_a_failed_settle_of_a_bad_body_does_not_end_the_loop() -> None:
    bad = _Msg(b"{not json")
    receiver = _FakeReceiver([[bad], [_msg()]])
    receiver.fail_settle.add("dead_letter")
    seen = await _run(receiver, ["complete"])
    assert len(seen) == 1
    assert [kind for kind, _ in receiver.calls] == ["complete"]


def test_the_retry_delay_grows_and_is_capped() -> None:
    delays = [retry_delay(n) for n in range(1, MAX_RETRIES + 1)]
    assert delays[0] == 30
    assert delays == sorted(delays)
    assert max(delays) == 900


async def _run_with_reschedule(
    receiver: _FakeReceiver, rescheduled: list[tuple[bytes, int]], *, fail: bool = False
) -> None:
    stop = asyncio.Event()

    async def handle(body: Any) -> Outcome:
        stop.set()
        return "retry"

    async def reschedule(message: Any, raw: bytes, attempt: int) -> None:
        if fail:
            raise RuntimeError("queue unreachable")
        rescheduled.append((raw, attempt))

    await asyncio.wait_for(
        run_receiver(receiver, handle, stop, idle_seconds=0.01, reschedule=reschedule), 2
    )


async def test_a_retry_completes_the_message_and_schedules_a_copy_with_the_next_attempt() -> None:
    m = _msg()
    receiver = _FakeReceiver([[m]])
    rescheduled: list[tuple[bytes, int]] = []
    await _run_with_reschedule(receiver, rescheduled)
    assert [kind for kind, _ in receiver.calls] == ["complete"]
    assert [attempt for _, attempt in rescheduled] == [1]
    assert json.loads(rescheduled[0][0])["dedupe_key"] == "k"


async def test_the_attempt_counter_is_read_from_the_message_whatever_its_key_type() -> None:
    m = _msg()
    m.application_properties = {b"retry": 3}  # the SDK may give the keys as bytes
    receiver = _FakeReceiver([[m]])
    rescheduled: list[tuple[bytes, int]] = []
    await _run_with_reschedule(receiver, rescheduled)
    assert [attempt for _, attempt in rescheduled] == [4]


async def test_after_the_last_attempt_the_message_is_dead_lettered() -> None:
    m = _msg()
    m.application_properties = {"retry": MAX_RETRIES}
    receiver = _FakeReceiver([[m]])
    rescheduled: list[tuple[bytes, int]] = []
    await _run_with_reschedule(receiver, rescheduled)
    assert [kind for kind, _ in receiver.calls] == ["dead_letter"]
    assert rescheduled == []


async def test_when_the_copy_cannot_be_scheduled_the_message_is_abandoned_not_lost() -> None:
    receiver = _FakeReceiver([[_msg()]])
    await _run_with_reschedule(receiver, [], fail=True)
    assert [kind for kind, _ in receiver.calls] == ["abandon"]


def test_a_retry_copy_gets_the_next_attempt_in_its_id() -> None:
    from app.receiver import retry_message_id

    assert retry_message_id("key-1", 3) == "key-1:retry3"
    assert retry_message_id("key-1:retry3", 4) == "key-1:retry4"  # the old attempt is replaced


def test_only_a_trailing_retry_suffix_is_stripped() -> None:
    """A dedupe key may contain ``:retry`` itself: two timers must not end up with one copy id."""
    from app.receiver import retry_message_id

    assert retry_message_id("case:retry-reminder:1", 2) == "case:retry-reminder:1:retry2"
    assert retry_message_id("case:retry-reminder:2", 2) != retry_message_id(
        "case:retry-reminder:1", 2
    )
    assert retry_message_id("case:retry-reminder:1:retry2", 3) == "case:retry-reminder:1:retry3"


def test_a_retry_id_never_passes_the_service_bus_limit() -> None:
    """The copy's id is the original's plus ``:retryNN``: a long original is hashed, the same
    original always gives the same copy id, and it stays short however many times it is retried."""
    from app.receiver import MAX_MESSAGE_ID, retry_message_id

    long_id = "x" * 125  # fits as an id, but not with ":retry20"
    first = retry_message_id(long_id, 20)
    assert len(first) <= MAX_MESSAGE_ID and first.startswith("sha256:")
    assert retry_message_id(long_id, 20) == first
    again = retry_message_id(first, 21)  # a copy of a copy
    assert len(again) <= MAX_MESSAGE_ID and again.endswith(":retry21")
