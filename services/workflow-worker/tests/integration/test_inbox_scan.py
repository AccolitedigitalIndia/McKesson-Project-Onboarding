"""The controller side of the signal: receive it, scan the inbox table, hand each onboarding on.

The API sends ``pg_notify`` when it stores an event. ``InboxSignal`` receives it,
``scan_inbox`` scans the table, ``run_consumer`` ties them together. The evaluation itself is not
written, so the handler here is a recorder. These tests commit their rows (see conftest.py).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.main import create_app
from app.repository.parameters import whole_number
from app.runtime.claim import PendingEvent, claim
from app.runtime.inbox import HandlerLeftWork, run_consumer, scan_inbox
from app.runtime.inbox_signal import InboxSignal
from tests.integration.conftest import SYSTEM, World
from tests.sql_files import SCRIPTS_DIR, statements

pytestmark = pytest.mark.usefixtures("clean")

MAX_ATTEMPTS = 3  # the value the tests set for the inbox_max_attempts parameter


async def until(check: Callable[[], bool | Awaitable[bool]], timeout: float = 4.0) -> bool:
    """Poll until the check is true. A test waits for what it expects, not for a fixed time."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        result = check()
        if (await result) if isinstance(result, Awaitable) else result:
            return True
        await asyncio.sleep(0.05)
    return False


async def finish(session: AsyncSession, case: uuid.UUID, events: list[PendingEvent]) -> None:
    """What a handler must do: mark its events processed and move the wake-up on."""
    if events:
        await session.execute(
            text("UPDATE runtime.event_inbox SET status = 'processed' WHERE uid = ANY(:u)"),
            {"u": [e.inbox_uid for e in events]},
        )
    await session.execute(
        text("UPDATE runtime.onboarding_case SET next_wake_up = NULL WHERE uid = :c"), {"c": case}
    )


class Recorder:
    """A handler that records what it was given, and finishes properly."""

    def __init__(self) -> None:
        self.calls: list[tuple[uuid.UUID, list[PendingEvent]]] = []

    async def __call__(
        self, session: AsyncSession, case: uuid.UUID, events: list[PendingEvent]
    ) -> None:
        self.calls.append((case, events))
        await finish(session, case, events)


async def one(world: World, sql: str) -> Any:
    async with world.engine.connect() as conn:
        return (await conn.exec_driver_sql(sql)).one()


# ---------------------------------------------------------------- the signal
async def test_a_signal_wakes_the_waiter_and_a_quiet_wait_times_out(
    world: World, database_url: str
) -> None:
    signal = InboxSignal(database_url)
    await signal.start()
    try:
        assert await signal.wait(2) is True, "a connection always asks for one scan"
        assert await signal.wait(0.2) is False
        async with world.engine.begin() as conn:
            await conn.exec_driver_sql("SELECT pg_notify('workflow_inbox', 'anything')")
        assert await signal.wait(2) is True
    finally:
        await signal.close()


async def test_a_burst_of_signals_is_one_wake_up(world: World, database_url: str) -> None:
    signal = InboxSignal(database_url)
    await signal.start()
    try:
        await signal.wait(2)
        async with world.engine.begin() as conn:
            for n in range(5):
                await conn.exec_driver_sql(f"SELECT pg_notify('workflow_inbox', '{n}')")
        assert await signal.wait(2) is True
        assert await signal.wait(0.3) is False, "the five were one"
    finally:
        await signal.close()


async def test_a_signal_on_another_channel_is_ignored(world: World, database_url: str) -> None:
    signal = InboxSignal(database_url)
    await signal.start()
    try:
        await signal.wait(2)
        async with world.engine.begin() as conn:
            await conn.exec_driver_sql("SELECT pg_notify('something_else', 'x')")
        assert await signal.wait(0.3) is False
    finally:
        await signal.close()


async def test_a_dropped_connection_is_rebuilt_and_asks_for_a_scan(
    world: World, database_url: str
) -> None:
    signal = InboxSignal(database_url, reconnect_delay=0.1)
    await signal.start()
    try:
        await signal.wait(2)
        pid = signal.server_pid
        assert pid is not None
        async with world.engine.begin() as conn:
            await conn.exec_driver_sql(f"SELECT pg_terminate_backend({pid})")
        assert await signal.wait(5) is True, "signals sent while it was down are gone: scan"
        assert signal.server_pid not in (None, pid)
        async with world.engine.begin() as conn:
            await conn.exec_driver_sql("SELECT pg_notify('workflow_inbox', 'again')")
        assert await signal.wait(2) is True, "and it listens again"
    finally:
        await signal.close()


# ---------------------------------------------------------------- the scan
async def test_a_scan_hands_every_due_onboarding_on_once_with_its_events_oldest_first(
    world: World,
) -> None:
    first, second, third = await world.case(), await world.case(), await world.case()
    newer = await world.event(first, received="1 minute")
    older = await world.event(first, received="1 hour")
    await world.event(second)
    await world.event(third)
    recorder = Recorder()
    result = await scan_inbox(world.sessions, recorder)
    assert (result.cases, result.events, result.failed) == (3, 4, [])
    assert {c for c, _ in recorder.calls} == {first, second, third}
    by_case = dict(recorder.calls)
    assert [e.inbox_uid for e in by_case[first]] == [older, newer]
    assert (await one(world, "SELECT count(*) FROM runtime.event_inbox WHERE status = 'new'"))[
        0
    ] == 0
    again = await scan_inbox(world.sessions, recorder)
    assert again.cases == 0, "nothing is due any more"


async def test_a_scan_of_an_empty_inbox_does_nothing(world: World) -> None:
    await world.case()
    recorder = Recorder()
    result = await scan_inbox(world.sessions, recorder)
    assert result.cases == 0 and recorder.calls == []


async def test_an_onboarding_due_only_by_its_timer_is_handed_on_with_no_events(
    world: World,
) -> None:
    case = await world.case(wake="-1 minute")
    recorder = Recorder()
    result = await scan_inbox(world.sessions, recorder)
    assert result.cases == 1 and recorder.calls == [(case, [])]


async def test_a_scan_can_be_limited(world: World) -> None:
    for _ in range(3):
        await world.event(await world.case())
    recorder = Recorder()
    assert (await scan_inbox(world.sessions, recorder, limit=2)).cases == 2
    assert (await scan_inbox(world.sessions, recorder)).cases == 1


# ---------------------------------------------------------------- when the handler fails
async def test_a_handler_that_raises_is_rolled_back_counted_and_does_not_stop_the_scan(
    world: World,
) -> None:
    bad, good = await world.case(), await world.case()
    bad_event = await world.event(bad, received="1 hour")
    await world.event(good, received="1 minute")
    seen: list[uuid.UUID] = []

    async def handler(session: AsyncSession, case: uuid.UUID, events: list[PendingEvent]) -> None:
        seen.append(case)
        if case == bad:
            await session.execute(
                text("UPDATE runtime.onboarding_case SET status = 'on_hold' WHERE uid = :c"),
                {"c": case},
            )
            raise RuntimeError("boom")
        await finish(session, case, events)

    result = await scan_inbox(world.sessions, handler)
    assert seen == [bad, good], "the failure did not stop the scan"
    assert (result.cases, result.failed) == (1, [bad])
    status = await one(world, f"SELECT status FROM runtime.onboarding_case WHERE uid = '{bad}'")
    assert status[0] == "active", "what the handler wrote was rolled back"
    row = await one(
        world,
        f"SELECT status, attempts, last_error FROM runtime.event_inbox WHERE uid = '{bad_event}'",
    )
    assert tuple(row) == ("new", 1, "RuntimeError"), "the error type is kept, never its message"
    async with world.sessions() as s:
        assert await claim(s, bad) is True, "the lock was released"


async def test_the_failed_onboarding_is_not_tried_again_in_the_same_scan(world: World) -> None:
    case = await world.case()
    await world.event(case)
    calls = 0

    async def handler(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError

    await scan_inbox(world.sessions, handler)
    assert calls == 1


@pytest.mark.usefixtures("parameters")
async def test_an_event_is_failed_for_good_after_its_attempts_and_then_left_alone(
    world: World,
) -> None:
    await set_parameter(world, str(MAX_ATTEMPTS))
    case = await world.case()
    event = await world.event(case)

    async def handler(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        raise RuntimeError

    for expected in ("new", "new", "failed"):
        await scan_inbox(world.sessions, handler)
        row = await one(world, f"SELECT status FROM runtime.event_inbox WHERE uid = '{event}'")
        assert row[0] == expected
    recorder = Recorder()
    assert (await scan_inbox(world.sessions, recorder)).cases == 0
    row = await one(world, f"SELECT attempts FROM runtime.event_inbox WHERE uid = '{event}'")
    assert row[0] == MAX_ATTEMPTS


async def test_a_handler_that_leaves_an_event_new_counts_as_a_failure(world: World) -> None:
    case = await world.case()
    event = await world.event(case)

    async def lazy(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        await session.execute(
            text("UPDATE runtime.onboarding_case SET next_wake_up = NULL WHERE uid = :c"), {"c": c}
        )

    result = await scan_inbox(world.sessions, lazy)
    assert result.failed == [case] and result.cases == 0
    row = await one(
        world, f"SELECT status, attempts, last_error FROM runtime.event_inbox WHERE uid = '{event}'"
    )
    assert tuple(row) == ("new", 1, HandlerLeftWork.__name__)


async def test_a_timer_wake_that_fails_is_pushed_on_so_it_does_not_repeat_every_scan(
    world: World,
) -> None:
    case = await world.case(wake="-1 minute")

    async def broken(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        raise RuntimeError

    assert (await scan_inbox(world.sessions, broken)).failed == [case]
    row = await one(
        world,
        "SELECT next_wake_up > now() + interval '4 minutes' FROM runtime.onboarding_case "
        f"WHERE uid = '{case}'",
    )
    assert row[0] is True
    recorder = Recorder()
    assert (await scan_inbox(world.sessions, recorder)).cases == 0


async def test_an_event_that_arrives_during_an_evaluation_sends_the_signal_again(
    world: World, database_url: str
) -> None:
    case = await world.case()
    await world.event(case)
    late: list[uuid.UUID] = []

    async def handler(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        late.append(await world.event(c))  # the listener stores another while this one runs
        await finish(session, c, events)

    signal = InboxSignal(database_url)
    await signal.start()
    try:
        await signal.wait(2)
        result = await scan_inbox(world.sessions, handler)
        assert result.cases == 1
        assert await signal.wait(2) is True, "the one left waiting was announced"
    finally:
        await signal.close()
    row = await one(world, f"SELECT status FROM runtime.event_inbox WHERE uid = '{late[0]}'")
    assert row[0] == "new"
    recorder = Recorder()
    await scan_inbox(world.sessions, recorder)
    assert [e.inbox_uid for _, evs in recorder.calls for e in evs] == late


# ---------------------------------------------------------------- the consumer loop
async def start_consumer(
    world: World, database_url: str, handler: Recorder, fallback: float
) -> tuple[InboxSignal, asyncio.Event, asyncio.Task[None]]:
    signal = InboxSignal(database_url)
    await signal.start()
    stop = asyncio.Event()
    task = asyncio.create_task(
        run_consumer(
            signal,
            world.sessions,
            handler,
            fallback_seconds=fallback,
            stop=stop,
        )
    )
    return signal, stop, task


async def stop_consumer(signal: InboxSignal, stop: asyncio.Event, task: asyncio.Task[None]) -> None:
    stop.set()
    signal.wake()
    await asyncio.wait_for(task, 5)
    await signal.close()


async def test_the_consumer_scans_when_it_is_signalled_and_not_before(
    world: World, database_url: str
) -> None:
    recorder = Recorder()
    signal, stop, task = await start_consumer(world, database_url, recorder, fallback=60)
    try:
        await asyncio.sleep(0.3)  # the first scan found nothing, and nothing is on a timer
        case = await world.case()
        event = await world.event(case)  # stored, no signal: the consumer does not know
        await asyncio.sleep(0.5)
        assert recorder.calls == []
        async with world.engine.begin() as conn:
            await conn.exec_driver_sql(f"SELECT pg_notify('workflow_inbox', '{event}')")
        assert await until(lambda: len(recorder.calls) == 1), "the signal made it scan the table"
        assert recorder.calls[0][0] == case
    finally:
        await stop_consumer(signal, stop, task)


async def test_the_consumer_finds_what_was_stored_while_it_was_not_running(
    world: World, database_url: str
) -> None:
    case = await world.case()
    await world.event(case)  # before the consumer exists: its signal went nowhere
    recorder = Recorder()
    signal, stop, task = await start_consumer(world, database_url, recorder, fallback=60)
    try:
        assert await until(lambda: len(recorder.calls) == 1)
    finally:
        await stop_consumer(signal, stop, task)


async def test_the_fallback_timer_finds_an_event_whose_signal_was_lost(
    world: World, database_url: str
) -> None:
    recorder = Recorder()
    signal, stop, task = await start_consumer(world, database_url, recorder, fallback=0.3)
    try:
        await asyncio.sleep(0.2)
        case = await world.case()
        await world.event(case)  # no signal at all
        assert await until(lambda: len(recorder.calls) == 1), "the timer scan found it"
    finally:
        await stop_consumer(signal, stop, task)


async def test_the_consumer_stops_when_asked(world: World, database_url: str) -> None:
    recorder = Recorder()
    signal, stop, task = await start_consumer(world, database_url, recorder, fallback=60)
    await asyncio.sleep(0.2)
    await stop_consumer(signal, stop, task)
    assert task.done() and task.exception() is None


# ---------------------------------------------------------------- the whole way: API to controller
async def test_an_event_posted_to_the_api_makes_the_controller_scan(
    world: World, database_url: str
) -> None:
    """POST /events stores the event and signals. The fallback is 60 s, so only the signal can
    explain the handler being called within a few seconds."""
    case = await world.case()
    recorder = Recorder()
    settings = Settings(
        database_url=database_url,
        service_token=None,
        consumer_enabled=True,
        fallback_scan_seconds=60,
    )
    app = create_app(settings, handler=recorder)
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        assert await until(lambda: app.state.session_factory is not None)
        await asyncio.sleep(0.3)  # the consumer's first scan is done
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/events",
                json={
                    "event_type": "portal.customer.signed_in",
                    "dedupe_key": f"e2e:{uuid.uuid4()}",
                    "subject": {"onboarding_id": str(case)},
                },
            )
        assert response.status_code == 202
        assert response.json()["onboarding_case_uid"] == str(case)
        assert await until(lambda: len(recorder.calls) == 1)
    called_case, events = recorder.calls[0]
    assert called_case == case
    assert [e.inbox_uid for e in events] == [uuid.UUID(response.json()["inbox_uid"])]
    assert events[0].event_type == "portal.customer.signed_in"
    assert events[0].envelope["subject"] == {"onboarding_id": str(case)}


# ---------------------------------------------------------------- switching it on
def test_the_consumer_is_off_by_default_and_cannot_be_on_without_an_evaluation() -> None:
    assert Settings(database_url="postgresql://x@localhost/db").consumer_enabled is False
    with pytest.raises(RuntimeError, match="evaluation handler"):
        create_app(Settings(database_url="postgresql://x@localhost/db", consumer_enabled=True))


# ------------------------------------------------------ the attempt limit is a config parameter
async def set_parameter(world: World, value: str, scope: str = "provider") -> None:
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE config.config_parameter SET value_text = '{value}' "
            f"WHERE param_key = 'inbox_max_attempts' AND config_scope = '{scope}'"
        )


async def restore_parameters(world: World) -> None:
    """Put config.config_parameter back as the seed script has it."""
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "DELETE FROM config.config_parameter "
            "WHERE param_key = 'inbox_max_attempts' AND config_scope <> 'provider'"
        )
        for statement in statements((SCRIPTS_DIR / "047_config_parameters.sql").read_text("utf-8")):
            await conn.exec_driver_sql(statement)


async def insert_foundation(world: World, value: str) -> None:
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO config.config_parameter (created_by, updated_by, param_key, "
            "config_scope, value_text, unit) "
            f"VALUES ('{SYSTEM}', '{SYSTEM}', 'inbox_max_attempts', 'foundation', "
            f"'{value}', 'attempts')"
        )


async def fail_once(world: World, case: uuid.UUID) -> str:
    async def broken(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        raise RuntimeError

    await scan_inbox(world.sessions, broken)
    row = await one(
        world, f"SELECT status FROM runtime.event_inbox WHERE onboarding_case_uid = '{case}'"
    )
    return str(row[0])


@pytest_asyncio.fixture
async def parameters(world: World) -> AsyncIterator[None]:
    yield
    await restore_parameters(world)


async def test_the_seeded_limit_is_in_the_config_parameters(world: World) -> None:
    row = await one(
        world,
        "SELECT value_text, unit, config_scope FROM config.config_parameter "
        "WHERE param_key = 'inbox_max_attempts'",
    )
    assert tuple(row) == ("5", "attempts", "provider")


@pytest.mark.usefixtures("parameters")
async def test_the_limit_is_read_when_an_event_fails_so_a_change_applies_without_a_restart(
    world: World,
) -> None:
    case = await world.case()
    await world.event(case)
    assert await fail_once(world, case) == "new"  # attempt 1 of 5
    await set_parameter(world, "2")
    assert await fail_once(world, case) == "failed"  # attempt 2 of 2


@pytest.mark.usefixtures("parameters")
@pytest.mark.parametrize("value", ["abc", "0", "-3", "2.5", ""])
async def test_a_value_that_is_not_a_positive_whole_number_falls_back_to_five(
    world: World, value: str
) -> None:
    await set_parameter(world, value)
    case = await world.case()
    await world.event(case)
    for _ in range(4):
        assert await fail_once(world, case) == "new"
    assert await fail_once(world, case) == "failed"


@pytest.mark.usefixtures("parameters")
async def test_the_foundation_value_is_the_fallback_and_the_workflows_own_scope_wins(
    world: World,
) -> None:
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "DELETE FROM config.config_parameter "
            "WHERE param_key = 'inbox_max_attempts' AND config_scope = 'provider'"
        )
    await insert_foundation(world, "2")
    case = await world.case()
    await world.event(case)
    assert await fail_once(world, case) == "new"
    assert await fail_once(world, case) == "failed", "no provider value: the foundation one, 2"
    # with both, the provider's own wins
    async with world.engine.begin() as conn:
        for statement in statements((SCRIPTS_DIR / "047_config_parameters.sql").read_text("utf-8")):
            await conn.exec_driver_sql(statement)
    await set_parameter(world, "4")
    other = await world.case()
    await world.event(other)
    for _ in range(3):
        assert await fail_once(world, other) == "new"
    assert await fail_once(world, other) == "failed", "provider 4, not foundation 2"


async def test_the_parameter_reader_returns_the_value_the_default_or_the_fallback(
    world: World,
) -> None:
    case = await world.case()
    async with world.sessions() as s:
        assert await whole_number(s, "inbox_max_attempts", case, 9) == 5
        assert await whole_number(s, "reminder_first_gap", case, 9) == 14
        assert await whole_number(s, "no_such_parameter", case, 9) == 9
        assert await whole_number(s, "daily_sweep_time", case, 9) == 9, "02:00 is not a number"
        assert await whole_number(s, "inbox_max_attempts", uuid.uuid4(), 9) == 9, "no such case"
