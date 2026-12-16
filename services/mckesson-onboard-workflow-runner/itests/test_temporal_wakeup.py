"""Phase 2: events wake the workflow with nobody calling ``wake_case`` by hand.

The bridge listens for the event door's signal and wakes the case's workflow; at start (and on a
timer) it also wakes the cases that already have a new event. Same rig as Gate 1.
"""

# ruff: noqa: F811
from __future__ import annotations

import asyncio

from app.runtime.inbox_signal import InboxSignal
from app.temporal.bridge import due_cases, open_cases, run_bridge
from app.temporal.worker import build_worker
from itests.test_temporal_gate1 import (  # noqa: F401, F811  (rig is a fixture)
    Rig,
    _review_is_open,
    rig,  # noqa: F401
    until,
)


async def _bridge(r: Rig, stop: asyncio.Event, fallback: float = 30.0) -> asyncio.Task[None]:
    signal = InboxSignal(r.settings.listen_dsn)
    await signal.start()
    task = asyncio.create_task(
        run_bridge(
            signal, r.env.client, r.settings, r.sessions, fallback_seconds=fallback, stop=stop
        )
    )
    task.add_done_callback(lambda _t: None)
    r.closers = [signal]  # type: ignore[attr-defined]
    return task


async def _stop(r: Rig, stop: asyncio.Event, task: asyncio.Task[None]) -> None:
    stop.set()
    for s in r.closers:  # type: ignore[attr-defined]
        s.wake()
    await asyncio.wait_for(task, 10)
    for s in r.closers:  # type: ignore[attr-defined]
        await s.close()


async def test_events_from_the_door_and_from_staff_wake_the_workflow(rig: Rig) -> None:
    stop = asyncio.Event()
    async with build_worker(rig.env.client, rig.settings, rig.activities().all()):
        bridge = await _bridge(rig, stop)
        try:
            case = await rig.start_case("wake-a")  # no wake_case call anywhere in this test
            await until(lambda: _review_is_open(rig, case), "the Sales review task")
            await rig.release(case)  # the approval is an event too

            async def step_two() -> bool:
                return "S02" in await rig.steps(case)

            await until(step_two, "Step 2 after the release")
        finally:
            await _stop(rig, stop, bridge)


async def test_the_bridge_finds_an_event_stored_while_nothing_was_listening(rig: Rig) -> None:
    case = await rig.start_case("wake-b")  # stored, signal lost: no bridge yet
    assert [str(c) for c in await due_cases(rig.sessions)] == [case]
    stop = asyncio.Event()
    async with build_worker(rig.env.client, rig.settings, rig.activities().all()):
        bridge = await _bridge(rig, stop)  # the first pass at start wakes it
        try:
            await until(lambda: _review_is_open(rig, case), "the Sales review task")
        finally:
            await _stop(rig, stop, bridge)


async def test_adoption_starts_a_workflow_for_an_open_case_with_nothing_new(rig: Rig) -> None:
    """Cut-over: a case the legacy loops were driving has no new event, but must get a workflow."""
    case = await rig.start_case("adopt-a")
    await rig.write("UPDATE runtime.event_inbox SET status = 'processed'")
    assert await due_cases(rig.sessions) == []
    assert [str(c) for c in await open_cases(rig.sessions)] == [case]
    stop = asyncio.Event()
    signal = InboxSignal(rig.settings.listen_dsn)
    await signal.start()
    task = asyncio.create_task(
        run_bridge(
            signal,
            rig.env.client,
            rig.settings,
            rig.sessions,
            fallback_seconds=30.0,
            stop=stop,
            adopt_on_start=True,
        )
    )
    try:

        async def started() -> bool:
            handle = rig.env.client.get_workflow_handle(f"case-{case}")
            try:
                return (await handle.describe()).status is not None
            except Exception:
                return False

        await until(started, "the adopted case's workflow to exist", seconds=20)
    finally:
        stop.set()
        signal.wake()
        await asyncio.wait_for(task, 10)
        await signal.close()
