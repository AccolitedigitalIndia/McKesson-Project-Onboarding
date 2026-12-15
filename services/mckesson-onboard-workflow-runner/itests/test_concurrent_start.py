"""Two start events at once: the database, not luck, keeps one primary and one account owner.

Real transactions on their own connections (committed rows), because the shared ``db`` fixture is
one connection in a savepoint and cannot hold two transactions. Each test cleans up what it made.
"""
# ruff: noqa: E501

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from mckesson_db import normalize_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.errors import ApiError
from app.repository.intake import IntakeRepository
from app.runtime.actions.base import Context
from app.runtime.actions.tenant import CreateTenant, CreateUser
from app.schemas import EventIn
from itests.helpers import start_event

pytestmark = pytest.mark.usefixtures("fresh_workflow_schema")


@pytest_asyncio.fixture
async def world_engine(database_url: str) -> AsyncIterator[tuple[AsyncEngine, str]]:
    eng = create_async_engine(normalize_url(database_url))
    prefix = f"CONC{uuid.uuid4().hex[:6].upper()}"
    yield eng, prefix
    async with eng.begin() as c:
        tenants = f"(SELECT uid FROM onboard.tenant WHERE tenant_code LIKE '{prefix}%')"
        await c.exec_driver_sql(f"DELETE FROM runtime.tenant_id WHERE tenant_uid IN {tenants}")
        await c.exec_driver_sql(
            f"CREATE TEMP TABLE _u AS SELECT user_uid FROM onboard.user_tenant WHERE tenant_uid IN {tenants}"
        )
        await c.exec_driver_sql(f"DELETE FROM onboard.user_tenant WHERE tenant_uid IN {tenants}")
        await c.exec_driver_sql(
            "DELETE FROM onboard.user_addon_info WHERE user_uid IN (SELECT user_uid FROM _u)"
        )
        await c.exec_driver_sql('DELETE FROM onboard."user" WHERE uid IN (SELECT user_uid FROM _u)')
        await c.exec_driver_sql(f"DELETE FROM onboard.tenant WHERE tenant_code LIKE '{prefix}%'")
    await eng.dispose()


def start(opportunity: str, prefix: str, account: str, email: str) -> EventIn:
    body: dict[str, Any] = start_event(opportunity)
    body["tenant"] = {
        "name": "Concurrent Clinic",
        "salesforce_account_id": account,
        "code": f"{prefix}_{opportunity.split('-')[-1]}",
    }
    body["contact"] = {"email": email, "first_name": "C"}
    return EventIn.model_validate(body)


async def blocked(task: asyncio.Task[Any], seconds: float = 0.7) -> bool:
    """True when the task is still waiting after a while (it is queued behind a lock)."""
    done, _ = await asyncio.wait({task}, timeout=seconds)
    return not done


async def test_two_contacts_of_one_new_tenant_make_one_primary(
    world_engine: tuple[AsyncEngine, str],
) -> None:
    engine, prefix = world_engine
    account = f"001-{prefix}-A"
    first_session, second_session = AsyncSession(engine), AsyncSession(engine)
    try:
        repo1 = IntakeRepository(first_session)
        ev1 = start("006-c-1", prefix, account, f"{prefix.lower()}.one@example.invalid")
        tenant, _ = await repo1.create_tenant(f"{prefix}_T", "Concurrent Clinic")
        await first_session.commit()

        async def make(session: AsyncSession, ev: EventIn) -> None:
            ctx = Context(
                repo=IntakeRepository(session), event=ev, definition=None, tenant_uid=tenant
            )  # type: ignore[arg-type]
            await CreateUser(CreateUser.params_model()).execute(ctx)

        await make(first_session, ev1)  # holds the tenant's lock until it commits
        ev2 = start("006-c-2", prefix, account, f"{prefix.lower()}.two@example.invalid")
        waiting = asyncio.create_task(make(second_session, ev2))
        assert await blocked(waiting), "the second contact waits for the first (no lock, no wait)"
        await first_session.commit()
        await waiting
        await second_session.commit()
        async with engine.connect() as c:
            primaries = (
                await c.exec_driver_sql(
                    "SELECT count(*) FROM onboard.user_tenant ut JOIN onboard.user_addon_info a "
                    f"ON a.user_uid = ut.user_uid WHERE ut.tenant_uid = '{tenant}' AND a.is_primary"
                )
            ).scalar_one()
            members = (
                await c.exec_driver_sql(
                    f"SELECT count(*) FROM onboard.user_tenant WHERE tenant_uid = '{tenant}'"
                )
            ).scalar_one()
        assert (primaries, members) == (1, 2)
    finally:
        await first_session.close()
        await second_session.close()


async def test_two_opportunities_of_one_new_account_make_one_tenant_and_the_loser_retries(
    world_engine: tuple[AsyncEngine, str],
) -> None:
    engine, prefix = world_engine
    account = f"001-{prefix}-B"
    s1, s2 = AsyncSession(engine), AsyncSession(engine)
    try:

        async def tenant_of(session: AsyncSession, ev: EventIn) -> uuid.UUID | None:
            ctx = Context(repo=IntakeRepository(session), event=ev, definition=None)  # type: ignore[arg-type]
            await CreateTenant(CreateTenant.params_model()).execute(ctx)
            return ctx.tenant_uid

        t1 = await tenant_of(
            s1, start("006-d-1", prefix, account, f"{prefix.lower()}.a@example.invalid")
        )
        loser = asyncio.create_task(
            tenant_of(s2, start("006-d-2", prefix, account, f"{prefix.lower()}.b@example.invalid"))
        )
        assert await blocked(loser), "the second waits on the unique Salesforce Account index"
        await s1.commit()
        with pytest.raises(ApiError) as lost:
            await loser
        assert lost.value.code == "salesforce_account_taken" and lost.value.status_code == 409
        await s2.rollback()
        # the sender retries (the ingest retries a 409): it now finds the first one's tenant
        retried = await tenant_of(
            s2, start("006-d-2", prefix, account, f"{prefix.lower()}.b@example.invalid")
        )
        assert retried == t1
        await s2.commit()
    finally:
        await s1.close()
        await s2.close()
