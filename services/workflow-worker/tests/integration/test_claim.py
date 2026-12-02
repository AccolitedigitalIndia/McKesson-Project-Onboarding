"""The row lock that serializes the controller (runtime/claim.py).

A lock between two workers needs two connections that both see the data, so these tests commit
their rows (the seed scripts, then their own onboardings) and delete them again afterwards.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.runtime.claim import claim, claim_next, notify_pending, pending_events
from tests.integration.conftest import World

pytestmark = pytest.mark.usefixtures("clean")
SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"


# ---------------------------------------------------------------- what is due
async def test_nothing_is_claimed_when_nothing_is_due(world: World) -> None:
    await world.case()
    await world.case(wake="1 hour")
    async with world.sessions() as s:
        assert await claim_next(s) is None


async def test_an_onboarding_with_a_new_event_is_claimed(world: World) -> None:
    case = await world.case()
    await world.event(case)
    async with world.sessions() as s:
        assert await claim_next(s) == case


async def test_an_event_already_processed_does_not_make_it_due(world: World) -> None:
    case = await world.case()
    for status in ("processed", "ignored", "failed"):
        await world.event(case, status=status)
    async with world.sessions() as s:
        assert await claim_next(s) is None


async def test_a_wake_up_that_has_come_makes_it_due_and_one_in_the_future_does_not(
    world: World,
) -> None:
    due = await world.case(wake="-1 minute")
    await world.case(wake="1 hour")
    async with world.sessions() as s:
        assert await claim_next(s) == due


async def test_a_finished_onboarding_is_woken_only_by_an_event(world: World) -> None:
    for status in ("cancelled", "complete"):
        await world.case(wake="-1 minute", status=status)
    async with world.sessions() as s:
        assert await claim_next(s) is None
    cancelled = await world.case(status="cancelled")
    await world.event(cancelled)
    async with world.sessions() as s:
        assert await claim_next(s) == cancelled


async def test_the_onboarding_that_has_waited_longest_goes_first(world: World) -> None:
    newer = await world.case()
    await world.event(newer, received="1 minute")
    older = await world.case()
    await world.event(older, received="1 hour")
    woken = await world.case(wake="-10 minutes")
    async with world.sessions() as a, world.sessions() as b, world.sessions() as c:
        assert [await claim_next(a), await claim_next(b), await claim_next(c)] == [
            older,
            woken,
            newer,
        ]


# ---------------------------------------------------------------- one evaluation at a time
async def test_a_claimed_onboarding_is_skipped_by_every_other_worker(world: World) -> None:
    case = await world.case()
    await world.event(case)
    async with world.sessions() as first, world.sessions() as second:
        assert await claim_next(first) == case
        assert await claim_next(second) is None, "nothing else is due, and this one is busy"
        assert await claim(second, case) is False, "a trigger that names it does not wait either"
        await first.commit()
        assert await claim(second, case) is True, "the commit released it"


async def test_a_worker_takes_the_next_onboarding_instead_of_waiting(world: World) -> None:
    first_case = await world.case()
    await world.event(first_case, received="1 hour")
    second_case = await world.case()
    await world.event(second_case, received="1 minute")
    async with world.sessions() as a, world.sessions() as b:
        assert await claim_next(a) == first_case
        assert await claim_next(b) == second_case


async def test_a_rollback_releases_the_lock(world: World) -> None:
    case = await world.case()
    await world.event(case)
    async with world.sessions() as first, world.sessions() as second:
        assert await claim_next(first) == case
        await first.rollback()
        assert await claim_next(second) == case


async def test_the_lock_is_released_when_the_connection_is_lost(world: World) -> None:
    case = await world.case()
    await world.event(case)
    first = world.sessions()
    assert await claim_next(first) == case
    await first.invalidate()  # the connection is dropped, as in a crash
    await first.close()
    async with world.sessions() as second:
        assert await claim_next(second) == case


async def test_claiming_an_unknown_onboarding_is_false(world: World) -> None:
    async with world.sessions() as s:
        assert await claim(s, uuid.uuid4()) is False


# ---------------------------------------------------------------- why NO KEY UPDATE
async def test_the_listener_can_add_an_event_while_an_evaluation_holds_the_lock(
    world: World,
) -> None:
    case = await world.case()
    await world.event(case)
    async with world.sessions() as worker:
        assert await claim_next(worker) == case
        # the listener inserts an inbox row for the same onboarding: it must not wait
        await asyncio.wait_for(world.event(case), timeout=3)
        assert len(await pending_events(worker, case)) == 2


async def test_a_plain_for_update_would_have_made_the_listener_wait(world: World) -> None:
    """The reason for NO KEY UPDATE: the same insert under FOR UPDATE hits the lock timeout."""
    case = await world.case()
    async with world.sessions() as worker:
        await worker.execute(
            text(f"SELECT uid FROM runtime.onboarding_case WHERE uid = '{case}' FOR UPDATE")
        )
        async with world.engine.begin() as conn:
            await conn.exec_driver_sql("SET LOCAL lock_timeout = '300ms'")
            with pytest.raises(DBAPIError, match="lock timeout"):
                await conn.exec_driver_sql(
                    "INSERT INTO runtime.event_inbox (created_by, updated_by, tenant_uid, "
                    "dedupe_key, event_type, source, status, onboarding_case_uid) "
                    f"VALUES ('{SYSTEM}', '{SYSTEM}', '{world.tenant}', 'claim:{uuid.uuid4()}', "
                    f"'x.y', 'portal', 'new', '{case}')"
                )


async def test_a_second_evaluator_does_wait_under_no_key_update(world: World) -> None:
    """The lock does what it is for: a plain blocking claim of the same row waits."""
    case = await world.case()
    async with world.sessions() as worker, world.sessions() as other:
        assert await claim(worker, case) is True
        await other.execute(text("SET LOCAL lock_timeout = '300ms'"))
        with pytest.raises(DBAPIError, match="lock timeout"):
            await other.execute(
                text(
                    f"SELECT uid FROM runtime.onboarding_case WHERE uid = '{case}' "
                    "FOR NO KEY UPDATE"
                )
            )


# ---------------------------------------------------------------- the events inside the lock
async def test_pending_events_are_this_onboardings_new_events_oldest_first(world: World) -> None:
    case = await world.case()
    other = await world.case()
    newest = await world.event(case, received="1 minute")
    oldest = await world.event(case, received="2 hours")
    await world.event(case, status="processed", received="3 hours")
    await world.event(other)
    async with world.sessions() as s:
        assert await claim(s, case)
        found = await pending_events(s, case)
    assert [e.inbox_uid for e in found] == [oldest, newest]
    assert found[0].event_type == "portal.customer.signed_in"
    assert found[0].envelope == {"subject": {}} and found[0].attempts == 0


async def test_notify_pending_says_whether_events_are_still_waiting(world: World) -> None:
    case = await world.case()
    async with world.sessions() as s:
        assert await notify_pending(s, case) is False
    await world.event(case)
    async with world.sessions() as s:
        assert await notify_pending(s, case) is True
