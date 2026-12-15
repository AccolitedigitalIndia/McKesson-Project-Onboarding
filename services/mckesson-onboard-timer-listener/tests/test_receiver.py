from __future__ import annotations

import asyncio
import json
from typing import Any

from app.handler import Outcome
from app.receiver import run_receiver


class _Msg:
    def __init__(self, body: bytes) -> None:
        self.body = iter([body])  # the SDK gives the body as an iterable of byte chunks


class _FakeReceiver:
    def __init__(self, batches: list[list[_Msg]]) -> None:
        self.batches = batches
        self.calls: list[tuple[str, Any]] = []

    async def receive_messages(self, **_: Any) -> list[_Msg]:
        return self.batches.pop(0) if self.batches else []

    async def complete_message(self, m: _Msg) -> None:
        self.calls.append(("complete", m))

    async def abandon_message(self, m: _Msg) -> None:
        self.calls.append(("abandon", m))

    async def dead_letter_message(self, m: _Msg, **kw: Any) -> None:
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
