"""The marker of a tenant the runner made is committed on its own; one event at a time per code."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import text

from app.repository.intake import IntakeRepository
from itests.conftest import World

pytestmark = pytest.mark.usefixtures("clean")


async def test_the_marker_survives_a_rollback_of_the_events_transaction(world: World) -> None:
    sf_id = f"001-marker-{uuid.uuid4().hex[:10]}"
    async with world.sessions() as session:
        repo = IntakeRepository(session)
        await repo.remember_tenant(world.tenant, sf_id)
        await session.rollback()  # the event's own transaction goes
    try:
        async with world.engine.connect() as conn:
            found = (
                await conn.execute(
                    text(
                        "SELECT tenant_uid FROM runtime.tenant_id "
                        "WHERE id_type = 'salesforce_account' AND id_value = :v"
                    ),
                    {"v": sf_id},
                )
            ).scalar_one_or_none()
        assert found == world.tenant
    finally:
        async with world.engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM runtime.tenant_id WHERE id_value = :v"), {"v": sf_id}
            )


async def test_two_events_on_one_code_run_one_after_the_other(world: World) -> None:
    code = f"LOCK_{uuid.uuid4().hex[:8].upper()}"
    order: list[str] = []
    first_has_it = asyncio.Event()
    release = asyncio.Event()

    async def first() -> None:
        async with world.sessions() as session:
            await IntakeRepository(session).lock_tenant_code(code)
            order.append("first locked")
            first_has_it.set()
            await release.wait()
            order.append("first done")
            await session.commit()

    async def second() -> None:
        await first_has_it.wait()
        async with world.sessions() as session:
            await IntakeRepository(session).lock_tenant_code(code)
            order.append("second locked")
            await session.commit()

    one, two = asyncio.create_task(first()), asyncio.create_task(second())
    await first_has_it.wait()
    await asyncio.sleep(0.3)
    assert order == ["first locked"], "the second waits for the first's transaction"
    release.set()
    await asyncio.gather(one, two)
    assert order == ["first locked", "first done", "second locked"]


async def test_another_code_is_not_held_up(world: World) -> None:
    async with world.sessions() as a, world.sessions() as b:
        await IntakeRepository(a).lock_tenant_code("CODE_A_" + uuid.uuid4().hex[:6])
        await asyncio.wait_for(
            IntakeRepository(b).lock_tenant_code("CODE_B_" + uuid.uuid4().hex[:6]), timeout=2
        )
        await a.rollback()
        await b.rollback()
