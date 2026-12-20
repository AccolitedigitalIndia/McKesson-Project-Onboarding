"""The controller side of the signal: receive it, scan the inbox table, hand each onboarding on.

The API sends ``pg_notify`` when it stores an event. ``InboxSignal`` receives it,
``scan_inbox`` scans the table, ``run_consumer`` ties them together. The evaluation itself is not
written, so the handler here is a recorder. These tests commit their rows (see conftest.py).
"""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import EVENT_SOURCE
from app.config import Settings
from app.config_client import ConfigUnavailable
from app.config_client import current as current_catalog
from app.config_client import use as use_catalog
from app.errors import ApiError, outage_delay
from app.identity import IdentityUnavailable
from app.main import create_app
from app.repository.parameters import whole_number
from app.runtime.claim import PendingEvent, claim, claim_next
from app.runtime.inbox import HandlerLeftWork, run_consumer, scan_inbox
from app.runtime.inbox_signal import InboxSignal
from itests.conftest import SYSTEM, World
from itests.helpers import TEST_TOKEN
from testing.sql_files import SCRIPTS_DIR, statements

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


async def test_an_onboarding_with_only_a_due_wake_up_is_not_handed_on(world: World) -> None:
    await world.case(wake="-1 minute")
    recorder = Recorder()
    result = await scan_inbox(world.sessions, recorder)
    assert result.cases == 0 and recorder.calls == []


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
        # inherent: a negative check (nothing may happen without a signal) can only be observed
        # over a window; the waits are windows, not synchronisation points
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
        service_tokens={EVENT_SOURCE: TEST_TOKEN},
        consumer_enabled=True,
        fallback_scan_seconds=60,
    )
    app = create_app(settings, handler=recorder)
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        assert await until(lambda: app.state.session_factory is not None)
        await asyncio.sleep(0.3)  # inherent window: the consumer's first scan is done
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", headers={"X-Service-Token": TEST_TOKEN}
        ) as client:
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
def test_the_consumer_is_off_by_default() -> None:
    assert Settings(database_url="postgresql://x@localhost/db").consumer_enabled is False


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


# ---------------------------------------------------------------- an outage is not an attempt
def outage_note(count: int, ago: timedelta) -> str:
    since = (datetime.now(UTC) - ago).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"IdentityUnavailable (outage {count} since {since})"


async def make_due(world: World, event: uuid.UUID, *, ago: str = "1 hour") -> None:
    """The back-off is over: the failure was ``ago`` ago. A trigger keeps ``updated_at`` current on
    every update, so it is switched off (for this transaction) to put the time back."""
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql("SET LOCAL session_replication_role = replica")
        await conn.exec_driver_sql(
            f"UPDATE runtime.event_inbox SET updated_at = now() - interval '{ago}' "
            f"WHERE uid = '{event}'"
        )


@pytest.mark.parametrize("outage", [IdentityUnavailable("down"), ConfigUnavailable("down")])
async def test_an_outage_of_a_service_is_not_an_attempt_and_the_event_stays_retryable(
    world: World, outage: ApiError
) -> None:
    case = await world.case()
    event = await world.event(case)

    async def handler(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        raise outage

    for _ in range(MAX_ATTEMPTS + 3):  # more scans than there are attempts: it is never given up
        result = await scan_inbox(world.sessions, handler)
        assert result.failed == [case]
        await make_due(world, event)  # the wait is over
    row = await one(
        world, f"SELECT status, attempts, last_error FROM runtime.event_inbox WHERE uid = '{event}'"
    )
    assert row[0] == "new" and row[1] == 0, "no attempt was counted"
    assert re.fullmatch(
        rf"{type(outage).__name__} \(outage {MAX_ATTEMPTS + 3} since [0-9T:Z-]+\)", row[2]
    ), "the reason is shown, without counting"
    recorder = Recorder()
    assert (await scan_inbox(world.sessions, recorder)).cases == 1, "and it works once back"


async def test_an_event_that_failed_by_outage_waits_before_it_is_tried_again(world: World) -> None:
    case = await world.case()
    event = await world.event(case)
    calls: list[int] = []

    async def handler(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        calls.append(1)
        raise IdentityUnavailable("down")

    await scan_inbox(world.sessions, handler)
    assert len(calls) == 1
    assert (await scan_inbox(world.sessions, handler)).failed == [], "30 s have not passed"
    assert len(calls) == 1, "the onboarding is not even claimed: no call to the services"
    await make_due(world, event, ago="20 seconds")
    await scan_inbox(world.sessions, handler)
    assert len(calls) == 1
    await make_due(world, event, ago="35 seconds")
    await scan_inbox(world.sessions, handler)
    assert len(calls) == 2, "after 30 s it goes again"
    # the second outage waits 60 s
    await make_due(world, event, ago="40 seconds")
    await scan_inbox(world.sessions, handler)
    assert len(calls) == 2
    await make_due(world, event, ago="65 seconds")
    await scan_inbox(world.sessions, handler)
    assert len(calls) == 3


async def test_a_new_event_does_not_wait_for_the_back_off_of_an_older_one(world: World) -> None:
    case = await world.case()
    older = await world.event(case)

    async def down(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        raise IdentityUnavailable("down")

    await scan_inbox(world.sessions, down)  # the older one waits now
    await world.event(case)  # a fresh one arrives: no back-off on it
    recorder = Recorder()
    assert (await scan_inbox(world.sessions, recorder)).cases == 1
    assert older in [e.inbox_uid for e in recorder.calls[0][1]]


async def test_an_event_that_waited_long_is_not_out_of_time_at_its_first_outage(
    world: World,
) -> None:
    case = await world.case()
    event = await world.event(case, received="5 hours")

    async def handler(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        raise IdentityUnavailable("down")

    await scan_inbox(world.sessions, handler)
    row = await one(
        world, f"SELECT status, attempts FROM runtime.event_inbox WHERE uid = '{event}'"
    )
    assert row[0] == "new" and row[1] == 0, "the age of the event is not the age of the outage"


@pytest.mark.usefixtures("parameters")
async def test_an_outage_that_lasts_over_an_hour_is_counted_and_ends_in_failed(
    world: World,
) -> None:
    await set_parameter(world, str(MAX_ATTEMPTS))
    case = await world.case()
    event = await world.event(case, received="2 hours")
    async with world.engine.begin() as conn:  # the run began two hours ago
        await conn.exec_driver_sql(
            f"UPDATE runtime.event_inbox SET last_error = '{outage_note(4, timedelta(hours=2))}' "
            f"WHERE uid = '{event}'"
        )

    async def handler(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        raise IdentityUnavailable("down")

    await make_due(world, event)  # (setting the note touched updated_at)
    for _ in range(MAX_ATTEMPTS):
        await scan_inbox(world.sessions, handler)
        await make_due(world, event)
    row = await one(
        world, f"SELECT status, attempts FROM runtime.event_inbox WHERE uid = '{event}'"
    )
    assert row[0] == "failed" and row[1] == MAX_ATTEMPTS, "a person sees it now"


async def test_a_fresh_event_batched_with_an_old_one_keeps_its_own_outage_time_at_give_up(
    world: World,
) -> None:
    case = await world.case()
    old = await world.event(case, received="3 hours")
    fresh = await world.event(case)
    async with world.engine.begin() as conn:  # the old one has been failing by outage for 2 hours
        await conn.exec_driver_sql(
            f"UPDATE runtime.event_inbox SET last_error = '{outage_note(4, timedelta(hours=2))}' "
            f"WHERE uid = '{old}'"
        )

    async def handler(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        raise IdentityUnavailable("down")

    await make_due(world, old)
    await scan_inbox(world.sessions, handler)  # over the hour: counted, for both events
    old_row = await one(
        world, f"SELECT attempts, last_error FROM runtime.event_inbox WHERE uid = '{old}'"
    )
    fresh_row = await one(
        world, f"SELECT attempts, last_error FROM runtime.event_inbox WHERE uid = '{fresh}'"
    )
    assert old_row[0] == 1 and "(outage 5 since" in old_row[1]
    assert fresh_row[0] == 1 and re.fullmatch(
        r"IdentityUnavailable \(outage 1 since [0-9T:Z-]+\)", fresh_row[1]
    ), "its own count, not the old event's"
    since = datetime.strptime(
        re.search(r"since ([0-9T:Z-]+)\)", fresh_row[1]).group(1),
        "%Y-%m-%dT%H:%M:%SZ",  # type: ignore[union-attr]
    ).replace(tzinfo=UTC)
    assert datetime.now(UTC) - since < timedelta(minutes=5), (
        "its first outage is now, not 2 hours ago"
    )


@pytest.mark.parametrize("count", [1, 2, 3, 5, 6, 9, 25])
async def test_the_sql_back_off_is_the_python_back_off(world: World, count: int) -> None:
    """``claim.py`` repeats ``errors.outage_delay`` in SQL: they must not drift apart."""
    case = await world.case()
    event = await world.event(case)
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.event_inbox SET last_error = "
            f"'{outage_note(count, timedelta(minutes=1))}' WHERE uid = '{event}'"
        )
    delay = outage_delay(count)
    await make_due(world, event, ago=f"{delay - 5} seconds")
    async with world.sessions() as session:
        assert await claim_next(session) is None, f"outage {count}: still waiting at {delay - 5} s"
    await make_due(world, event, ago=f"{delay + 5} seconds")
    async with world.sessions() as session:
        assert await claim_next(session) == case, f"outage {count}: due at {delay + 5} s"


async def test_a_refused_key_is_an_attempt_not_an_outage(world: World) -> None:
    case = await world.case()
    event = await world.event(case)

    async def handler(session: AsyncSession, c: uuid.UUID, events: list[PendingEvent]) -> None:
        raise IdentityUnavailable("HTTP 403", transient=False)

    await scan_inbox(world.sessions, handler)
    row = await one(
        world, f"SELECT status, attempts FROM runtime.event_inbox WHERE uid = '{event}'"
    )
    assert row[0] == "new" and row[1] == 1


class ParameterDown:
    """The catalogue with the configurator-service down for the parameters only."""

    def __init__(self, real: Any) -> None:
        self._real = real

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    async def parameter(self, key: str, version: uuid.UUID | None) -> str | None:
        raise ConfigUnavailable("down")


async def test_a_failure_is_recorded_with_the_default_limit_when_the_configurator_is_down(
    world: World,
) -> None:
    """Recording a failure must not fail with the thing that failed: the attempt is counted, the
    other onboardings are still scanned."""
    bad, good = await world.case(), await world.case()
    bad_event = await world.event(bad, received="1 hour")
    await world.event(good, received="1 minute")
    real = current_catalog()
    use_catalog(ParameterDown(real))  # type: ignore[arg-type]
    try:

        async def handler(
            session: AsyncSession, case: uuid.UUID, events: list[PendingEvent]
        ) -> None:
            if case == bad:
                raise RuntimeError("boom")
            await finish(session, case, events)

        result = await scan_inbox(world.sessions, handler)
    finally:
        use_catalog(real)
    assert (result.cases, result.failed) == (1, [bad]), "the scan went on to the next onboarding"
    row = await one(
        world, f"SELECT status, attempts FROM runtime.event_inbox WHERE uid = '{bad_event}'"
    )
    assert tuple(row) == ("new", 1)


async def test_a_failure_that_cannot_be_recorded_does_not_stop_the_scan(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad, good = await world.case(), await world.case()
    await world.event(bad, received="1 hour")
    await world.event(good, received="1 minute")

    async def broken(*args: Any, **kwargs: Any) -> int:
        raise ConnectionError("the database dropped")

    monkeypatch.setattr("app.runtime.inbox.record_failure", broken)

    async def handler(session: AsyncSession, case: uuid.UUID, events: list[PendingEvent]) -> None:
        if case == bad:
            raise RuntimeError("boom")
        await finish(session, case, events)

    result = await scan_inbox(world.sessions, handler)
    assert (result.cases, result.failed) == (1, [bad])


async def test_a_scan_hands_on_an_event_that_has_no_definition_link(world: World) -> None:
    """A dead letter raised while the configurator-service was down is in the inbox without its
    ``event_definition_uid`` (the controller finds it by its type): the scan must not skip it."""
    case = await world.case()
    uid = await world.event(case)
    assert (
        await one(
            world,
            f"SELECT event_definition_uid IS NULL FROM runtime.event_inbox WHERE uid = '{uid}'",
        )
    )[0]
    recorder = Recorder()
    result = await scan_inbox(world.sessions, recorder)
    assert result.cases == 1 and [e.inbox_uid for _, evs in recorder.calls for e in evs] == [uid]
