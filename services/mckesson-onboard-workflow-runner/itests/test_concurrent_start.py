"""Two start events at once, against the real services: the opportunity lock is the runner's, the
case and the tenant are the services'."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.repository.intake import IntakeRepository
from app.runtime.actions import default_factory
from app.runtime.intake import accept_event
from app.schemas import EventIn
from itests.helpers import clean, live_clients, start_event


@pytest.fixture
async def engine(published: AsyncEngine, services: object) -> AsyncEngine:  # type: ignore[misc]
    yield published  # type: ignore[misc]
    await clean(published)


async def accept(engine: AsyncEngine, body: dict) -> object:  # type: ignore[type-arg]
    async with AsyncSession(engine) as session:
        return await accept_event(
            IntakeRepository(session),
            EventIn.model_validate(body),
            default_factory(live_clients()),
        )


async def tenants(engine: AsyncEngine) -> list[str]:
    async with engine.connect() as conn:
        rows = await conn.exec_driver_sql(
            "SELECT tenant_code FROM onboard.tenant WHERE tenant_type = 'external' "
            "AND tenant_code <> 'UNASSIGNED'"  # the migrations' own tenant
        )
        return [r[0] for r in rows]


async def count(engine: AsyncEngine, sql: str) -> int:
    async with engine.connect() as conn:
        return int((await conn.exec_driver_sql(sql)).scalar_one())


async def test_two_start_events_of_one_opportunity_make_one_case(engine: AsyncEngine) -> None:
    a = start_event("006-conc-1")
    b = start_event("006-conc-1")  # another dedupe key: another delivery of the same opportunity
    first, second = await asyncio.gather(accept(engine, a), accept(engine, b))
    ignored = [r for r in (first, second) if r.ignored_reason == "existing_customer"]  # type: ignore[attr-defined]
    started = [r for r in (first, second) if r.ignored_reason is None]  # type: ignore[attr-defined]
    assert len(ignored) == 1 and len(started) == 1
    assert await count(engine, "SELECT count(*) FROM runtime.onboarding_case") == 1
    assert len(await tenants(engine)) == 1, await tenants(engine)


async def test_two_opportunities_of_one_account_share_one_tenant(engine: AsyncEngine) -> None:
    one = start_event("006-conc-2")
    two = start_event("006-conc-3")
    two["tenant"] = {**one["tenant"]}  # the same Salesforce Account
    await asyncio.gather(accept(engine, one), accept(engine, two))
    assert await count(engine, "SELECT count(*) FROM runtime.onboarding_case") == 2
    assert len(await tenants(engine)) == 1, await tenants(engine)
