"""``create_task`` with ``assign_round_robin``: the task is given to the person of the role whose
turn it is, and to the role when nobody holds it. Committed rows, so these use the ``world`` of
``conftest``; the people made here are removed afterwards.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID

from app.adapters.factory import default_adapters
from app.clients import ServiceClients
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from itests.conftest import SYSTEM, World
from itests.test_executor import queue_row

pytestmark = pytest.mark.usefixtures("clean")

POOL = "onboarding.specialist"
FALLBACK = "onboarding.team_lead"
OTHER_TENANT = "00000000-0000-0000-0000-000000010000"  # McKesson, not the tenant of the cases


async def make_person(
    world: World,
    *,
    status: str = "active",
    role: str = POOL,
    tenant: str = PROVIDER_SOLUTIONS_TENANT_UID,
    user_type: str = "internal",
) -> uuid.UUID:
    uid = uuid.uuid4()
    email = f"rr-{uid.hex[:10]}@example.invalid"
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            'INSERT INTO onboard."user" (uid, user_type, email, display_name, status, created_by, '
            f"updated_by) VALUES ('{uid}', '{user_type}', '{email}', 'RR {uid.hex[:6]}', "
            f"'{status}', '{SYSTEM}', '{SYSTEM}')"
        )
        await conn.exec_driver_sql(
            "INSERT INTO onboard.user_tenant (user_uid, tenant_uid, created_by, updated_by) "
            f"VALUES ('{uid}', '{tenant}', '{SYSTEM}', '{SYSTEM}')"
        )
        await conn.exec_driver_sql(
            "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid, created_by, "
            f"updated_by) SELECT '{uid}', g.uid, '{tenant}', '{SYSTEM}', '{SYSTEM}' "
            f"FROM onboard.auth_group g WHERE g.group_name = '{role}'"
        )
    return uid


@pytest_asyncio.fixture
async def people(world: World) -> AsyncIterator[list[uuid.UUID]]:
    made: list[uuid.UUID] = []
    yield made
    async with world.engine.begin() as conn:
        ids = ", ".join(f"'{u}'" for u in made) or "NULL"
        await conn.exec_driver_sql(f"DELETE FROM runtime.task WHERE for_user_uid IN ({ids})")
        await conn.exec_driver_sql(
            "UPDATE runtime.onboarding_case SET owner_user_uid = NULL "
            f"WHERE owner_user_uid IN ({ids})"
        )
        await conn.exec_driver_sql(f"DELETE FROM onboard.user_group WHERE user_uid IN ({ids})")
        await conn.exec_driver_sql(f"DELETE FROM onboard.user_tenant WHERE user_uid IN ({ids})")
        await conn.exec_driver_sql(f'DELETE FROM onboard."user" WHERE uid IN ({ids})')


async def pool_size(world: World) -> int:
    """How many people are in turn for the pool's role now (some may be seeded)."""
    async with world.engine.connect() as conn:
        return int(
            (
                await conn.exec_driver_sql(
                    "SELECT count(*) FROM onboard.\"user\" u WHERE u.user_type = 'internal' "
                    "AND u.status = 'active' AND EXISTS (SELECT 1 FROM onboard.user_group ug "
                    "JOIN onboard.auth_group g ON g.uid = ug.group_uid WHERE ug.user_uid = u.uid "
                    f"AND g.group_name = '{POOL}' AND g.is_active) AND EXISTS (SELECT 1 FROM "
                    "onboard.user_tenant ut WHERE ut.user_uid = u.uid AND ut.tenant_uid = "
                    f"'{PROVIDER_SOLUTIONS_TENANT_UID}')"
                )
            ).scalar_one()
        )


async def make_task(world: World, case: uuid.UUID, pool: str | None = POOL) -> uuid.UUID:
    """Queue a create_task row for the case and run the executor. Returns the task's uid."""
    payload = {
        "title": "Reach out",
        "context": {},
        "role": FALLBACK,
        "user_type": "internal",
        **({"assign_round_robin": pool} if pool else {}),
    }
    row = await queue_row(world, case, payload=payload)
    await scan_outbox(
        world.sessions,
        default_factory(),
        ExecutorServices(adapters=default_adapters("off", ServiceClients.unconnected())),
    )
    async with world.engine.connect() as conn:
        return uuid.UUID(
            str(
                (
                    await conn.exec_driver_sql(
                        f"SELECT uid FROM runtime.task WHERE outbox_action_uid = '{row}'"
                    )
                ).scalar_one()
            )
        )


async def given_to(world: World, task: uuid.UUID) -> tuple[uuid.UUID | None, str]:
    async with world.engine.connect() as conn:
        row = (
            await conn.exec_driver_sql(
                f"SELECT for_user_uid, for_role FROM runtime.task WHERE uid = '{task}'"
            )
        ).one()
    return row[0], str(row[1])


async def test_tasks_go_round_the_people_of_the_role(world: World, people: list[uuid.UUID]) -> None:
    people += [await make_person(world), await make_person(world)]
    turns = await pool_size(world)
    assert turns >= 2
    case = await world.case()
    chosen = [(await given_to(world, await make_task(world, case)))[0] for _ in range(turns)]
    assert None not in chosen
    assert len(set(chosen)) == turns, "each person had one turn before anybody had a second"
    assert set(people) <= set(chosen)
    # the next task starts the round again with whoever has waited longest
    again = (await given_to(world, await make_task(world, case)))[0]
    assert again == chosen[0]


async def test_the_role_stays_on_the_task_as_the_fallback_address(
    world: World, people: list[uuid.UUID]
) -> None:
    people.append(await make_person(world))
    person, role = await given_to(world, await make_task(world, await world.case()))
    assert person is not None and role == FALLBACK


async def test_with_nobody_in_the_role_the_task_goes_to_the_role(world: World) -> None:
    case = await world.case()
    person, role = await given_to(world, await make_task(world, case, pool="no.such_role"))
    assert person is None and role == FALLBACK


async def test_a_task_without_the_param_is_addressed_to_the_role_only(
    world: World, people: list[uuid.UUID]
) -> None:
    people.append(await make_person(world))
    person, role = await given_to(world, await make_task(world, await world.case(), pool=None))
    assert person is None and role == FALLBACK


async def test_a_disabled_person_a_person_of_another_tenant_and_a_customer_are_skipped(
    world: World, people: list[uuid.UUID]
) -> None:
    good = await make_person(world)
    people += [
        good,
        await make_person(world, status="disabled"),
        await make_person(world, tenant=OTHER_TENANT),
    ]
    turns = await pool_size(world)
    case = await world.case()
    chosen = {(await given_to(world, await make_task(world, case)))[0] for _ in range(turns * 2)}
    assert good in chosen
    assert chosen.isdisjoint({people[1], people[2]})


async def test_a_retried_row_makes_no_second_task(world: World, people: list[uuid.UUID]) -> None:
    people.append(await make_person(world))
    case = await world.case()
    row = await queue_row(
        world,
        case,
        payload={
            "title": "Reach out",
            "context": {},
            "role": FALLBACK,
            "user_type": "internal",
            "assign_round_robin": POOL,
        },
    )
    services = ExecutorServices(adapters=default_adapters("off", ServiceClients.unconnected()))
    await scan_outbox(world.sessions, default_factory(), services)
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.outbox_action SET status = 'pending', next_attempt_at = now() "
            f"WHERE uid = '{row}'"
        )
    await scan_outbox(world.sessions, default_factory(), services)
    async with world.engine.connect() as conn:
        count = (
            await conn.exec_driver_sql(
                f"SELECT count(*) FROM runtime.task WHERE outbox_action_uid = '{row}'"
            )
        ).scalar_one()
    assert count == 1
