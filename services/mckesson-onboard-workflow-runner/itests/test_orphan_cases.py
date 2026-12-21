"""Cases that no start event of ours ever claimed are found and reported (PR 89 review, item 5).

A case is made by case-service and committed on its own; the runner's inbox row (the start event)
is committed later. If intake fails in between (a later action refuses the event, the runner dies),
the case stays with no event attached, and no re-send may ever come. Nothing deletes it: the check
logs it, so a person sees it, once it is older than ``orphan_case_age_seconds`` (a case still
being started is not an orphan).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.runtime.scheduled import alert_orphan_cases
from itests.conftest import World

pytestmark = pytest.mark.usefixtures("clean")

HOUR = 3600.0


async def age(engine: AsyncEngine, case: uuid.UUID, seconds: int) -> None:
    async with engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.onboarding_case SET created_at = now() - interval '{seconds} seconds' "
            f"WHERE uid = '{case}'"
        )


async def test_an_old_case_with_no_event_is_reported_and_the_others_are_not(
    world: World,
) -> None:
    orphan = await world.case()
    await age(world.engine, orphan, 2 * 3600)
    young = await world.case()  # made a minute ago: its start event may be about to commit
    await age(world.engine, young, 60)
    started = await world.case()
    await age(world.engine, started, 2 * 3600)
    await world.event(started)  # an old case that has its event is a running onboarding

    found = await alert_orphan_cases(world.sessions, HOUR)

    assert found.count == 1
    assert found.case_uids == [orphan]
    assert found.oldest_seconds >= 2 * 3600


async def test_an_event_the_runner_ignored_does_not_make_a_case_a_running_onboarding(
    world: World,
) -> None:
    """An 'ignored' inbox row (a duplicate or an existing customer) never started the case."""
    case = await world.case()
    await age(world.engine, case, 2 * 3600)
    await world.event(case, status="ignored")
    found = await alert_orphan_cases(world.sessions, HOUR)
    assert found.case_uids == [case]


async def test_nothing_is_reported_when_every_case_has_its_event(world: World) -> None:
    case = await world.case()
    await age(world.engine, case, 5 * 3600)
    await world.event(case)
    found = await alert_orphan_cases(world.sessions, HOUR)
    assert (found.count, found.case_uids) == (0, [])


async def test_the_age_is_the_limit(world: World) -> None:
    case = await world.case()
    await age(world.engine, case, 30 * 60)
    assert (await alert_orphan_cases(world.sessions, HOUR)).count == 0
    assert (await alert_orphan_cases(world.sessions, 10 * 60)).count == 1


async def test_only_a_sample_of_ids_is_listed_but_all_are_counted(world: World) -> None:
    for _ in range(3):
        await age(world.engine, await world.case(), 2 * 3600)
    found = await alert_orphan_cases(world.sessions, HOUR, sample=2)
    assert found.count == 3 and len(found.case_uids) == 2
