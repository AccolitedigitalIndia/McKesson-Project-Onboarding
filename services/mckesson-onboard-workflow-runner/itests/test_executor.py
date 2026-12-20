"""The action executor against committed rows: claiming, sending, retrying, giving up, the signal.

A lock between two executors, and a signal received on another connection, need rows that are really
committed, so these tests use the ``world`` of ``conftest`` (and its ``clean`` fixture).
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from mckesson_db.workflow_constants import ActionType

from app.channels import OUTBOX_CHANNEL
from app.config import Settings
from app.config_client import ConfigUnavailable
from app.config_client import current as current_catalog
from app.config_client import use as use_catalog
from app.executor.base import ActionSender, PermanentFailure, SendContext
from app.executor.factory import SenderFactory, default_factory
from app.executor.outbox import notify_outbox, run_executor, scan_outbox
from app.executor.senders.task import CreateTaskPayload, CreateTaskSender
from app.identity import IdentityUnavailable
from app.main import create_app
from app.runtime.inbox_signal import InboxSignal
from itests.conftest import SYSTEM, World

pytestmark = pytest.mark.usefixtures("clean")

TASK_PAYLOAD = {
    "role": "sales.account_manager",
    "user_type": "internal",
    "title": "Sales review of what was found",
    "context": {"Tenant": "Patel Ophthalmology"},
    "on_complete": {"event": "command_center.case.released"},
    "step": "S01",
}


async def until(check: Callable[[], Awaitable[bool]], timeout: float = 5.0) -> bool:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if await check():
            return True
        await asyncio.sleep(0.05)
    return False


async def queue_row(
    world: World,
    case: uuid.UUID,
    *,
    action_type: str = "create_task",
    payload: dict[str, Any] | None = None,
    status: str = "pending",
    retry_count: int = 0,
    next_attempt: str = "-1 second",
    claimed: str | None = None,
    step_instance: uuid.UUID | None = None,
) -> uuid.UUID:
    uid = uuid.uuid4()
    # a task row names no queue (they were retired); an adapter row names its operation
    columns = "" if action_type == "create_task" else "adapter_operation_uid, "
    target = (
        ""
        if action_type == "create_task"
        else "(SELECT o.uid FROM config.adapter_operation o JOIN config.adapter a "
        "ON a.uid = o.adapter_uid WHERE a.adapter_key = 'npi' AND o.operation_key = 'lookup'), "
    )
    claimed_sql = f"now() - interval '{claimed}'" if claimed else "NULL"
    instance_sql = f"'{step_instance}'" if step_instance else "NULL"
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO runtime.outbox_action (uid, created_by, updated_by, tenant_uid, "
            f"onboarding_case_uid, workflow_step_instance_uid, action_type, {columns}payload, "
            "idempotency_key, status, retry_count, next_attempt_at, claimed_at) "
            f"VALUES ('{uid}', '{SYSTEM}', '{SYSTEM}', '{world.tenant}', '{case}', "
            f"{instance_sql}, '{action_type}', {target}"
            f"'{json.dumps(payload or TASK_PAYLOAD)}'::jsonb, 'test:{uid}', '{status}', "
            f"{retry_count}, now() + interval '{next_attempt}', {claimed_sql})"
        )
    return uid


async def step_instance(world: World, case: uuid.UUID, code: str = "S01") -> uuid.UUID:
    uid = uuid.uuid4()
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO runtime.workflow_step_instance (uid, created_by, updated_by, tenant_uid, "
            "onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope, status) "
            f"SELECT '{uid}', '{SYSTEM}', '{SYSTEM}', '{world.tenant}', '{case}', "
            f"'{world.version}', s.uid, 'onboarding', 'started' FROM config.workflow_step s "
            f"WHERE s.workflow_version_uid = '{world.version}' AND s.code = '{code}'"
        )
    return uid


async def row(world: World, uid: uuid.UUID) -> dict[str, Any]:
    async with world.engine.connect() as conn:
        r = (
            (
                await conn.exec_driver_sql(
                    "SELECT status, retry_count, last_error, sent_at IS NOT NULL AS sent, "
                    "claimed_at IS NOT NULL AS claimed, "
                    "extract(epoch FROM next_attempt_at - now()) AS wait "
                    f"FROM runtime.outbox_action WHERE uid = '{uid}'"
                )
            )
            .mappings()
            .one()
        )
    return dict(r)


async def scalar(world: World, sql: str) -> Any:
    async with world.engine.connect() as conn:
        return (await conn.exec_driver_sql(sql)).scalar_one_or_none()


class Boom(ActionSender):
    """A sender that always fails after writing: the write must not be kept."""

    action_type = ActionType.CREATE_TASK
    payload_model = CreateTaskPayload
    payload: CreateTaskPayload

    async def send(self, ctx: SendContext) -> None:
        await CreateTaskSender(self.payload).send(ctx)  # a task is written ...
        raise RuntimeError("the outside system is down")  # ... and then the send fails


class Refuses(Boom):
    async def send(self, ctx: SendContext) -> None:
        raise PermanentFailure("this can never work")


class Counting(ActionSender):
    """Records each row it is given, slowly, so that two executors overlap."""

    action_type = ActionType.CREATE_TASK
    payload_model = CreateTaskPayload
    payload: CreateTaskPayload
    seen: list[uuid.UUID] = []

    async def send(self, ctx: SendContext) -> None:
        await asyncio.sleep(0.05)
        Counting.seen.append(ctx.item.uid)


class Hangs(Boom):
    async def send(self, ctx: SendContext) -> None:
        await asyncio.sleep(30)


def only(sender: type[ActionSender]) -> SenderFactory:
    return SenderFactory([sender])


# ------------------------------------------------------------------------------ create_task
async def test_a_create_task_row_becomes_a_task_and_is_marked_done(world: World) -> None:
    case = await world.case()
    instance = await step_instance(world, case)
    uid = await queue_row(world, case, step_instance=instance)
    result = await scan_outbox(world.sessions, default_factory())
    assert result.sent == 1 and result.uids == [uid]
    got = await row(world, uid)
    assert got["status"] == "done" and got["sent"] and not got["claimed"]
    task = await scalar(
        world,
        "SELECT t.for_role || '|' || t.title || '|' || t.status || '|' || "
        "coalesce(t.completion_event_type, '') FROM runtime.task t "
        f"WHERE t.outbox_action_uid = '{uid}'",
    )
    assert task == (
        "sales.account_manager|Sales review of what was found|open|command_center.case.released"
    )
    ref = await scalar(
        world, f"SELECT task_ref FROM runtime.workflow_step_instance WHERE uid = '{instance}'"
    )
    task_uid = await scalar(
        world, f"SELECT uid FROM runtime.task WHERE outbox_action_uid = '{uid}'"
    )
    assert ref == str(task_uid), "the step instance points at its task"


async def test_a_row_is_sent_once_and_a_second_scan_finds_nothing(world: World) -> None:
    case = await world.case()
    await queue_row(world, case)
    assert (await scan_outbox(world.sessions, default_factory())).sent == 1
    again = await scan_outbox(world.sessions, default_factory())
    assert again.sent == 0 and again.uids == []
    assert (
        await scalar(
            world, f"SELECT count(*) FROM runtime.task WHERE onboarding_case_uid = '{case}'"
        )
        == 1
    )


async def test_a_task_that_a_retried_send_finds_is_not_made_twice(world: World) -> None:
    case = await world.case()
    uid = await queue_row(world, case)
    await scan_outbox(world.sessions, default_factory())
    async with world.engine.begin() as conn:  # as if the row had been claimed again after a crash
        await conn.exec_driver_sql(
            "UPDATE runtime.outbox_action SET status = 'processing', "
            f"claimed_at = now() - interval '1 hour' WHERE uid = '{uid}'"
        )
    again = await scan_outbox(world.sessions, default_factory(), claim_timeout_seconds=300)
    assert again.sent == 1
    assert (
        await scalar(world, f"SELECT count(*) FROM runtime.task WHERE outbox_action_uid = '{uid}'")
        == 1
    )
    assert (await row(world, uid))["status"] == "done"


# ------------------------------------------------------------------------------ what is claimed
async def test_a_row_for_an_operation_with_no_adapter_is_left_pending_and_untouched(
    world: World,
) -> None:
    case = await world.case()
    lookup = await queue_row(
        world, case, action_type="call_adapter", payload={"operation": "npi.lookup"}
    )
    result = await scan_outbox(world.sessions, default_factory())
    assert result.uids == []
    got = await row(world, lookup)
    assert got["status"] == "pending" and got["retry_count"] == 0 and not got["claimed"]


async def test_a_row_that_is_not_due_yet_is_not_sent(world: World) -> None:
    case = await world.case()
    later = await queue_row(world, case, next_attempt="1 hour")
    assert (await scan_outbox(world.sessions, default_factory())).uids == []
    assert (await row(world, later))["status"] == "pending"


async def test_a_row_claimed_a_moment_ago_is_left_and_a_stale_claim_is_taken_again(
    world: World,
) -> None:
    case = await world.case()
    fresh = await queue_row(world, case, status="processing", claimed="5 seconds")
    stale = await queue_row(world, case, status="processing", claimed="10 minutes")
    result = await scan_outbox(world.sessions, default_factory(), claim_timeout_seconds=300)
    assert result.uids == [stale]
    assert (await row(world, fresh))["status"] == "processing"
    assert (await row(world, stale))["status"] == "done"


async def test_rows_are_sent_oldest_first(world: World) -> None:
    case = await world.case()
    second = await queue_row(world, case, next_attempt="-1 minute")
    first = await queue_row(world, case, next_attempt="-1 hour")
    result = await scan_outbox(world.sessions, default_factory())
    assert result.uids == [first, second]


async def test_the_scan_stops_after_the_limit(world: World) -> None:
    case = await world.case()
    for _ in range(3):
        await queue_row(world, case)
    assert (await scan_outbox(world.sessions, default_factory(), limit=2)).sent == 2
    assert (await scan_outbox(world.sessions, default_factory())).sent == 1


# ------------------------------------------------------------------------------ failures
async def test_a_failed_send_is_counted_backed_off_and_leaves_no_write(world: World) -> None:
    case = await world.case()
    uid = await queue_row(world, case)
    result = await scan_outbox(world.sessions, only(Boom))
    assert result.retried == 1 and result.dead == 0
    got = await row(world, uid)
    assert got["status"] == "failed" and got["retry_count"] == 1
    assert got["last_error"] == "RuntimeError", "the type, never the message"
    assert 20 < got["wait"] <= 30, "the seeded base of 30 seconds"
    assert not got["claimed"] and not got["sent"]
    assert (
        await scalar(world, f"SELECT count(*) FROM runtime.task WHERE outbox_action_uid = '{uid}'")
        == 0
    )


async def test_each_failure_waits_twice_as_long(world: World) -> None:
    case = await world.case()
    uid = await queue_row(world, case, status="failed", retry_count=2)
    await scan_outbox(world.sessions, only(Boom))
    got = await row(world, uid)
    assert got["retry_count"] == 3 and 100 < got["wait"] <= 120, "30 * 2 * 2"


async def test_a_failed_row_is_sent_when_its_time_comes(world: World) -> None:
    case = await world.case()
    uid = await queue_row(world, case, status="failed", retry_count=1, next_attempt="-1 second")
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.outbox_action SET last_error = 'RuntimeError' WHERE uid = '{uid}'"
        )
    assert (await scan_outbox(world.sessions, default_factory())).sent == 1
    got = await row(world, uid)
    assert got["status"] == "done" and got["last_error"] is None and got["retry_count"] == 1


async def test_after_the_last_attempt_the_row_is_dead_and_the_controller_is_told(
    world: World,
) -> None:
    case = await world.case()
    uid = await queue_row(world, case, status="failed", retry_count=4)  # the seed allows 5
    result = await scan_outbox(world.sessions, only(Boom))
    assert result.dead == 1
    got = await row(world, uid)
    assert got["status"] == "dead_letter" and got["retry_count"] == 5
    event = await scalar(
        world,
        "SELECT event_type || '|' || status || '|' || (payload->'data'->>'error_type') || '|' "
        "|| (payload->'data'->>'action_type') || '|' || tenant_uid::text "
        f"FROM runtime.event_inbox WHERE onboarding_case_uid = '{case}'",
    )
    assert event == f"executor.call.failed|new|RuntimeError|create_task|{world.tenant}"
    assert (
        await scalar(
            world,
            f"SELECT dedupe_key FROM runtime.event_inbox WHERE onboarding_case_uid = '{case}'",
        )
        == f"executor:{uid}:dead_letter:1"
    )
    assert (await scan_outbox(world.sessions, default_factory())).uids == [], (
        "a dead row is not sent"
    )


async def test_a_permanent_failure_is_dead_at_once(world: World) -> None:
    case = await world.case()
    uid = await queue_row(world, case)
    result = await scan_outbox(world.sessions, only(Refuses))
    assert result.dead == 1
    got = await row(world, uid)
    assert got["status"] == "dead_letter" and got["retry_count"] == 1
    assert got["last_error"] == "PermanentFailure"


async def test_a_payload_that_does_not_fit_is_dead_at_once(world: World) -> None:
    case = await world.case()
    uid = await queue_row(world, case, payload={"role": "sales.account_manager"})  # no title
    assert (await scan_outbox(world.sessions, default_factory())).dead == 1
    assert (await row(world, uid))["status"] == "dead_letter"


async def test_a_task_for_a_kind_of_user_that_does_not_exist_is_dead_at_once(world: World) -> None:
    case = await world.case()
    uid = await queue_row(world, case, payload={**TASK_PAYLOAD, "user_type": "martian"})
    assert (await scan_outbox(world.sessions, default_factory())).dead == 1
    assert (await row(world, uid))["status"] == "dead_letter"


async def test_the_limit_and_the_backoff_are_config_parameters(world: World) -> None:
    async def setting(key: str, value: str) -> None:
        async with world.engine.begin() as conn:
            await conn.exec_driver_sql(
                f"UPDATE config.config_parameter SET value_text = '{value}' "
                f"WHERE param_key = '{key}' AND config_scope = 'provider'"
            )

    case = await world.case()
    try:
        await setting("outbox_max_attempts", "2")
        await setting("outbox_retry_base_seconds", "600")
        first = await queue_row(world, case)
        await scan_outbox(world.sessions, only(Boom))
        got = await row(world, first)
        assert got["status"] == "failed" and 500 < got["wait"] <= 600
        second = await queue_row(world, case, status="failed", retry_count=1)
        await scan_outbox(world.sessions, only(Boom))
        assert (await row(world, second))["status"] == "dead_letter", (
            "the second attempt is the last"
        )
    finally:
        await setting("outbox_max_attempts", "5")
        await setting("outbox_retry_base_seconds", "30")


# ------------------------------------------------------------------------------ two executors
async def test_two_executors_never_send_the_same_row(world: World) -> None:
    case = await world.case()
    uids = {await queue_row(world, case) for _ in range(6)}
    Counting.seen = []
    one, two = await asyncio.gather(
        scan_outbox(world.sessions, only(Counting), worker="a"),
        scan_outbox(world.sessions, only(Counting), worker="b"),
    )
    assert sorted(Counting.seen) == sorted(uids), "each row exactly once"
    assert one.sent + two.sent == 6
    assert one.sent > 0 and two.sent > 0, "both took part"


# ------------------------------------------------------------------------------ the signal
@pytest_asyncio.fixture
async def running(world: World, database_url: str) -> AsyncIterator[asyncio.Event]:
    stop = asyncio.Event()
    signal = InboxSignal(database_url, channel=OUTBOX_CHANNEL)
    await signal.start()
    task = asyncio.create_task(
        run_executor(signal, world.sessions, default_factory(), fallback_seconds=60, stop=stop)
    )
    # inherent: the executor gives no signal when its first scan is done, and the test needs it
    # idle before it queues a row; the pause is an observation window, not a synchronisation
    await asyncio.sleep(0.3)
    yield stop
    stop.set()
    signal.wake()
    await asyncio.wait_for(task, 5)
    await signal.close()


async def test_a_signal_wakes_the_executor_long_before_its_timer(
    world: World, running: asyncio.Event
) -> None:
    """The fallback is 60 seconds, so only the signal can explain a send within a few."""
    case = await world.case()
    uid = await queue_row(world, case)
    assert (await row(world, uid))["status"] == "pending", "nothing sends it by itself"
    async with world.sessions() as session:
        await notify_outbox(session)
        await session.commit()

    async def done() -> bool:
        return bool((await row(world, uid))["status"] == "done")

    assert await until(done), "the signal was not enough to send it"


async def test_the_app_runs_the_executor_when_it_is_switched_on(
    world: World, database_url: str
) -> None:
    case = await world.case()
    settings = Settings(
        database_url=database_url,
        executor_enabled=True,
        executor_fallback_scan_seconds=60,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        uid = await queue_row(world, case)
        async with world.sessions() as session:
            await notify_outbox(session)
            await session.commit()

        async def done() -> bool:
            return bool((await row(world, uid))["status"] == "done")

        assert await until(done)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/ready")).status_code == 200


def test_the_executor_is_off_by_default() -> None:
    assert Settings(database_url="postgresql://x@localhost/db").executor_enabled is False


async def test_a_send_that_runs_past_the_timeout_is_a_failed_attempt(world: World) -> None:
    case = await world.case()
    uid = await queue_row(world, case)
    result = await scan_outbox(world.sessions, only(Hangs), send_timeout_seconds=0.1)
    assert result.retried == 1 and result.sent == 0
    got = await row(world, uid)
    assert got["status"] == "failed" and got["retry_count"] == 1
    assert got["last_error"] == "TimeoutError"


async def test_the_claim_timeout_must_be_twice_the_send_timeout(world: World) -> None:
    with pytest.raises(ValueError):
        await scan_outbox(
            world.sessions, default_factory(), claim_timeout_seconds=60, send_timeout_seconds=60
        )


# the note a deferral leaves in last_error: the count and the time of the FIRST outage of the run
OUTAGE_NOTE = r"IdentityUnavailable \(outage {count} since \d{{4}}-\d\d-\d\dT\d\d:\d\d:\d\dZ\)"


def outage_note(count: int, ago: timedelta) -> str:
    since = (datetime.now(UTC) - ago).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"IdentityUnavailable (outage {count} since {since})"


class ServiceDown(Boom):
    """The user-service is down (what a sender that needs it raises)."""

    async def send(self, ctx: SendContext) -> None:
        raise IdentityUnavailable("unreachable (ConnectError)")


async def test_an_outage_is_not_an_attempt_the_row_waits_and_is_never_dead(world: World) -> None:
    case = await world.case()
    uid = await queue_row(world, case, status="failed", retry_count=4)  # one more would be the last
    result = await scan_outbox(world.sessions, only(ServiceDown))
    assert result.retried == 1 and result.dead == 0
    got = await row(world, uid)
    assert got["status"] == "failed", "waiting, not dead (the default limit is 5)"
    assert got["retry_count"] == 4, "an outage is not counted"
    assert re.fullmatch(OUTAGE_NOTE.format(count=1), got["last_error"]), "but the reason is shown"
    assert 20 < got["wait"] <= 30 and not got["claimed"]
    assert (
        await scalar(
            world, "SELECT count(*) FROM runtime.event_inbox WHERE event_type LIKE 'executor.%'"
        )
        == 0
    ), "the controller is not told of a dead letter that is not one"


async def test_the_wait_after_an_outage_doubles_and_stops_at_ten_minutes(world: World) -> None:
    case = await world.case()
    uid = await queue_row(world, case, status="failed")
    waits = []
    for _ in range(7):
        await scan_outbox(world.sessions, only(ServiceDown))
        got = await row(world, uid)
        waits.append(round(got["wait"] / 5) * 5)
        async with world.engine.begin() as conn:  # due again
            await conn.exec_driver_sql(
                f"UPDATE runtime.outbox_action SET next_attempt_at = now() - interval '1 second' "
                f"WHERE uid = '{uid}'"
            )
    assert waits == [30, 60, 120, 240, 480, 600, 600]
    got = await row(world, uid)
    assert got["retry_count"] == 0
    assert re.fullmatch(OUTAGE_NOTE.format(count=7), got["last_error"])


async def test_an_outage_that_lasts_over_an_hour_counts_as_an_attempt(world: World) -> None:
    """An hour from the FIRST outage of the run (kept in last_error), not from the row's age."""
    case = await world.case()
    uid = await queue_row(world, case, status="failed", retry_count=4)
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.outbox_action SET last_error = '{outage_note(3, timedelta(hours=2))}' "
            f"WHERE uid = '{uid}'"
        )
    result = await scan_outbox(world.sessions, only(ServiceDown))
    assert result.dead == 1, "the fifth attempt is the last: a service down for good is seen"
    got = await row(world, uid)
    assert got["status"] == "dead_letter" and got["retry_count"] == 5


async def test_a_row_that_waited_long_is_not_out_of_time_at_its_first_outage(
    world: World,
) -> None:
    """A scheduled action is hours old when it is first sent: its first blip is not an attempt."""
    case = await world.case()
    uid = await queue_row(world, case, status="failed", retry_count=4)
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.outbox_action SET created_at = now() - interval '5 hours' "
            f"WHERE uid = '{uid}'"
        )
    result = await scan_outbox(world.sessions, only(ServiceDown))
    assert result.dead == 0
    got = await row(world, uid)
    assert got["status"] == "failed" and got["retry_count"] == 4
    assert re.fullmatch(OUTAGE_NOTE.format(count=1), got["last_error"])


async def test_after_the_give_up_time_each_outage_counts_until_the_row_is_dead(
    world: World,
) -> None:
    """The note (with the first time) survives a counted failure, so the NEXT outage counts too."""
    case = await world.case()
    uid = await queue_row(world, case, status="failed", retry_count=2)
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.outbox_action SET last_error = '{outage_note(2, timedelta(hours=2))}' "
            f"WHERE uid = '{uid}'"
        )
    for expected in (3, 4):
        await scan_outbox(world.sessions, only(ServiceDown))
        got = await row(world, uid)
        assert got["retry_count"] == expected and got["status"] == "failed"
        async with world.engine.begin() as conn:  # due again
            await conn.exec_driver_sql(
                f"UPDATE runtime.outbox_action SET next_attempt_at = now() - interval '1 second' "
                f"WHERE uid = '{uid}'"
            )
    assert (await scan_outbox(world.sessions, only(ServiceDown))).dead == 1


class KeyRefused(Boom):
    """The user-service refuses the runner's key (401): not an outage."""

    async def send(self, ctx: SendContext) -> None:
        raise IdentityUnavailable("HTTP 401", transient=False)


async def test_a_refused_key_counts_as_an_attempt_and_ends_in_dead_letter(world: World) -> None:
    case = await world.case()
    uid = await queue_row(world, case, status="failed", retry_count=4)
    result = await scan_outbox(world.sessions, only(KeyRefused))
    assert result.dead == 1
    got = await row(world, uid)
    assert got["status"] == "dead_letter" and got["retry_count"] == 5


class ParameterDown:
    def __init__(self, real: Any) -> None:
        self._real = real

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    async def parameter(self, key: str, version: uuid.UUID | None) -> str | None:
        raise ConfigUnavailable("down")


async def test_a_failure_is_counted_with_the_defaults_when_the_configurator_is_down(
    world: World,
) -> None:
    case = await world.case()
    uid = await queue_row(world, case)
    real = current_catalog()
    use_catalog(ParameterDown(real))  # type: ignore[arg-type]
    try:
        result = await scan_outbox(world.sessions, only(Boom))
    finally:
        use_catalog(real)
    assert result.retried == 1
    got = await row(world, uid)
    assert got["status"] == "failed" and got["retry_count"] == 1
    assert 20 < got["wait"] <= 30, "the default base of 30 seconds"
