"""``create_task`` with ``auto_assign_owner`` ("Assign the case"): the system picks the case owner
from the people of the role, the one who owns the fewest open cases, and the task is recorded as
done. With nobody in the role, or with an owner already, a person picks as before. Committed rows,
so these use the ``world`` of ``conftest``.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from app.adapters.factory import default_adapters
from app.clients import ServiceClients
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from itests.conftest import SYSTEM, World
from itests.test_executor import queue_row
from itests.test_task_round_robin import (  # noqa: F401  (people is a fixture)
    FALLBACK,
    POOL,
    make_person,
    people,
    pool_size,
)

pytestmark = pytest.mark.usefixtures("clean")

APPROVER = "00000000-0000-0000-0002-000000000001"


@pytest_asyncio.fixture(autouse=True)
async def owner_event(world: World) -> AsyncIterator[None]:
    """The event a person's answer raises, defined as the workflow scripts define it (the world
    loads no workflow): it records the owner of the case. Removed afterwards if made here."""
    async with world.engine.begin() as conn:
        made = (
            await conn.exec_driver_sql(
                "INSERT INTO config.event_definition (created_by, updated_by, event_type, "
                "source_system, correlation_path, description) "
                f"VALUES ('{SYSTEM}', '{SYSTEM}', 'command_center.case.assigned', "
                "'command_center', '$.onboarding_id', 'The case owner') "
                "ON CONFLICT (event_type) DO NOTHING RETURNING uid"
            )
        ).scalar_one_or_none()
        if made is not None:
            await conn.exec_driver_sql(
                "INSERT INTO config.event_prerequisite_action (created_by, updated_by, "
                "event_definition_uid, position, action_type, params, enabled, status, "
                f"approved_by, approved_at) VALUES ('{SYSTEM}', '{SYSTEM}', '{made}', 1, "
                f"'assign_owner', '{{}}'::jsonb, true, 'approved', '{APPROVER}', now())"
            )
    yield
    if made is not None:
        async with world.engine.begin() as conn:
            await conn.exec_driver_sql(
                "DELETE FROM runtime.event_inbox WHERE event_type = 'command_center.case.assigned'"
            )
            await conn.exec_driver_sql(
                "DELETE FROM config.event_prerequisite_action "
                f"WHERE event_definition_uid = '{made}'"
            )
            await conn.exec_driver_sql(f"DELETE FROM config.event_definition WHERE uid = '{made}'")


async def run_assign(world: World, case: uuid.UUID, pool: str = POOL) -> uuid.UUID:
    """Queue the "Assign the case" row for the case and run the executor. Returns the row's uid."""
    row = await queue_row(
        world,
        case,
        payload={
            "title": "Assign the case",
            "context": {},
            "role": FALLBACK,
            "user_type": "internal",
            "auto_assign_owner": pool,
        },
    )
    await scan_outbox(
        world.sessions,
        default_factory(),
        ExecutorServices(adapters=default_adapters("off", ServiceClients.unconnected())),
    )
    return row


async def owner_of(world: World, case: uuid.UUID) -> uuid.UUID | None:
    async with world.engine.connect() as conn:
        found = (
            await conn.exec_driver_sql(
                f"SELECT owner_user_uid FROM runtime.onboarding_case WHERE uid = '{case}'"
            )
        ).scalar_one()
    return uuid.UUID(str(found)) if found else None


async def task_of(world: World, row: uuid.UUID) -> tuple[str, str | None] | None:
    async with world.engine.connect() as conn:
        found = (
            await conn.exec_driver_sql(
                f"SELECT status, outcome FROM runtime.task WHERE outbox_action_uid = '{row}'"
            )
        ).first()
    return (str(found[0]), found[1]) if found else None


async def test_the_system_picks_the_owner_and_records_the_task_as_done(
    world: World,
    people: list[uuid.UUID],  # noqa: F811
) -> None:
    people.append(await make_person(world))
    case = await world.case()
    row = await run_assign(world, case)
    owner = await owner_of(world, case)
    assert owner is not None
    assert await task_of(world, row) == ("done", "auto_assigned")
    async with world.engine.connect() as conn:
        raised = (
            await conn.exec_driver_sql(
                "SELECT count(*) FROM runtime.event_inbox WHERE event_type = "
                f"'command_center.case.assigned' AND onboarding_case_uid = '{case}'"
            )
        ).scalar_one()
    assert raised == 1, "the owner is set through the event a person's answer would raise"


async def test_cases_go_round_the_people_of_the_role(
    world: World,
    people: list[uuid.UUID],  # noqa: F811
) -> None:
    people += [await make_person(world), await make_person(world)]
    turns = await pool_size(world)
    owners = []
    for _ in range(turns):
        case = await world.case()
        await run_assign(world, case)
        owners.append(await owner_of(world, case))
    assert None not in owners
    assert len(set(owners)) == turns, "each person owns one case before anybody owns a second"
    assert set(people) <= set(owners)
    again = await world.case()
    await run_assign(world, again)
    assert await owner_of(world, again) == owners[0]


async def test_a_closed_case_no_longer_counts_against_its_owner(
    world: World,
    people: list[uuid.UUID],  # noqa: F811
) -> None:
    people.append(await make_person(world))
    turns = await pool_size(world)
    cases = []
    for _ in range(turns):
        case = await world.case()
        await run_assign(world, case)
        cases.append(case)
    first_owner = await owner_of(world, cases[0])
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.onboarding_case SET status = 'complete' WHERE uid = '{cases[0]}'"
        )
    next_case = await world.case()
    await run_assign(world, next_case)
    assert await owner_of(world, next_case) == first_owner


async def test_with_nobody_in_the_role_a_person_gets_the_task_to_pick(world: World) -> None:
    case = await world.case()
    row = await run_assign(world, case, pool="no.such_role")
    assert await owner_of(world, case) is None
    assert await task_of(world, row) == ("open", None)


async def test_a_case_that_has_an_owner_makes_no_task_and_keeps_it(
    world: World,
    people: list[uuid.UUID],  # noqa: F811
) -> None:
    people.append(await make_person(world))
    case = await world.case()
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.onboarding_case SET owner_user_uid = '{people[0]}' "
            f"WHERE uid = '{case}'"
        )
    row = await run_assign(world, case)
    assert await owner_of(world, case) == people[0]
    assert await task_of(world, row) is None


async def test_a_retried_row_picks_no_second_owner(
    world: World,
    people: list[uuid.UUID],  # noqa: F811
) -> None:
    people.append(await make_person(world))
    case = await world.case()
    row = await run_assign(world, case)
    owner = await owner_of(world, case)
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "UPDATE runtime.outbox_action SET status = 'pending', next_attempt_at = now() "
            f"WHERE uid = '{row}'"
        )
    await scan_outbox(
        world.sessions,
        default_factory(),
        ExecutorServices(adapters=default_adapters("off", ServiceClients.unconnected())),
    )
    assert await owner_of(world, case) == owner
    async with world.engine.connect() as conn:
        count = (
            await conn.exec_driver_sql(
                f"SELECT count(*) FROM runtime.task WHERE outbox_action_uid = '{row}'"
            )
        ).scalar_one()
    assert count == 1
    assert SYSTEM  # the rows above are made by the test helpers as the system user
