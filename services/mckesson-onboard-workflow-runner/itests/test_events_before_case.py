"""Events that come before their case, and cases that never get their start event.

A parked event is an inbox row with no case (``onboarding_case_uid`` NULL, status ``new``). It is
linked by the event that creates the case, never woken on its own, and expired when no case comes.
Committed data, like ``test_orphan_cases.py``.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.repository.intake import SYSTEM, CaseRef, IntakeRepository
from app.runtime.no_case import (
    EXPIRED_REASON,
    ORPHAN_TASK_TITLE,
    expire_parked_events,
    raise_orphan_tasks,
)
from app.temporal.bridge import due_cases
from itests.conftest import World

pytestmark = pytest.mark.usefixtures("clean")

DAY = 86400.0
ROLE = "onboarding.team_lead"


@pytest.fixture
async def parked_rows(world: World) -> AsyncIterator[None]:
    yield
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "DELETE FROM runtime.event_inbox WHERE dedupe_key LIKE 'parked:%'"
        )


async def park(
    engine: AsyncEngine, ident: str, *, received: str = "0 seconds", status: str = "new"
) -> uuid.UUID:
    """An event that came before its case: no case, no tenant."""
    uid = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO runtime.event_inbox (uid, created_by, updated_by, dedupe_key, "
            "event_type, source, status, external_system, external_id, received_at, payload) "
            f"VALUES ('{uid}', '{SYSTEM}', '{SYSTEM}', 'parked:{uid}', "
            "'salesforce.credit.decision', 'salesforce', "
            f"'{status}', 'opportunity', '{ident}', now() - interval '{received}', "
            "'{\"subject\": {}}'::jsonb)"
        )
    return uid


async def row(engine: AsyncEngine, uid: uuid.UUID) -> tuple[str, str | None, uuid.UUID | None]:
    async with engine.connect() as conn:
        found = (
            (
                await conn.exec_driver_sql(
                    "SELECT status, last_error, onboarding_case_uid FROM runtime.event_inbox "
                    f"WHERE uid = '{uid}'"
                )
            )
            .mappings()
            .one()
        )
    return found["status"], found["last_error"], found["onboarding_case_uid"]


@pytest.mark.usefixtures("parked_rows")
async def test_the_bridge_does_not_wake_a_case_for_an_event_with_no_case(world: World) -> None:
    await park(world.engine, "006-p1")
    assert await due_cases(world.sessions) == []


@pytest.mark.usefixtures("parked_rows")
async def test_the_event_that_creates_the_case_links_the_parked_events_of_its_subject(
    world: World,
) -> None:
    before = await park(world.engine, "006-p2", received="2 hours")
    other_subject = await park(world.engine, "006-other")
    case = await world.case()
    start = await world.event(case)  # the start event's own row
    async with world.sessions() as session:
        linked = await IntakeRepository(session).link_parked_events(
            CaseRef(case, world.tenant), "opportunity", "006-p2", except_uid=start
        )
        await session.commit()
    assert linked == 1
    assert (await row(world.engine, before))[2] == case
    assert (await row(world.engine, other_subject))[2] is None
    assert case in await due_cases(world.sessions)  # now it is a case with a new event


@pytest.mark.usefixtures("parked_rows")
async def test_a_parked_event_that_waited_too_long_is_expired_and_kept(world: World) -> None:
    old = await park(world.engine, "006-p3", received="2 days")
    young = await park(world.engine, "006-p4", received="1 hour")
    expired = await expire_parked_events(world.sessions, DAY)
    assert [e.inbox_uid for e in expired] == [old]
    assert await row(world.engine, old) == ("ignored", EXPIRED_REASON, None)
    assert (await row(world.engine, young))[0] == "new"


async def test_an_event_that_has_its_case_is_never_expired(world: World) -> None:
    case = await world.case()
    mine = await world.event(case, received="3 days")
    assert await expire_parked_events(world.sessions, DAY) == []
    assert (await row(world.engine, mine))[0] == "new"


async def _age_case(engine: AsyncEngine, case: uuid.UUID, seconds: int) -> None:
    async with engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.onboarding_case SET created_at = now() - interval '{seconds} seconds' "
            f"WHERE uid = '{case}'"
        )


async def _tasks(engine: AsyncEngine, case: uuid.UUID) -> list[tuple[str, str, str]]:
    async with engine.connect() as conn:
        rows = await conn.exec_driver_sql(
            "SELECT title, for_role, status FROM runtime.task "
            f"WHERE onboarding_case_uid = '{case}' ORDER BY created_at"
        )
        return [(r["title"], r["for_role"], r["status"]) for r in rows.mappings()]


async def test_a_case_with_no_start_event_gets_one_task_for_the_configured_role(
    world: World,
) -> None:
    orphan = await world.case()
    await _age_case(world.engine, orphan, 2 * 3600)
    young = await world.case()
    await _age_case(world.engine, young, 60)
    started = await world.case()
    await _age_case(world.engine, started, 2 * 3600)
    await world.event(started)

    assert await raise_orphan_tasks(world.sessions, 3600.0, ROLE) == 1
    assert await _tasks(world.engine, orphan) == [(ORPHAN_TASK_TITLE, ROLE, "open")]
    assert await _tasks(world.engine, young) == []
    assert await _tasks(world.engine, started) == []


async def test_no_second_task_while_one_is_open_or_before_the_age_has_passed(
    world: World,
) -> None:
    orphan = await world.case()
    await _age_case(world.engine, orphan, 2 * 3600)
    assert await raise_orphan_tasks(world.sessions, 3600.0, ROLE) == 1
    assert await raise_orphan_tasks(world.sessions, 3600.0, ROLE) == 0  # still open
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.task SET status = 'done' WHERE onboarding_case_uid = '{orphan}'"
        )
    assert await raise_orphan_tasks(world.sessions, 3600.0, ROLE) == 0  # closed a moment ago
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "UPDATE runtime.task SET created_at = now() - interval '2 hours' "
            f"WHERE onboarding_case_uid = '{orphan}'"
        )
    assert await raise_orphan_tasks(world.sessions, 3600.0, ROLE) == 1  # waited a full round
    assert len(await _tasks(world.engine, orphan)) == 2


async def test_a_cancelled_case_gets_no_task(world: World) -> None:
    case = await world.case(status="cancelled")
    await _age_case(world.engine, case, 2 * 3600)
    assert await raise_orphan_tasks(world.sessions, 3600.0, ROLE) == 0
