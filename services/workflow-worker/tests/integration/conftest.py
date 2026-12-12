"""Committed data for the tests that need two connections to see the same rows.

A lock between two workers, or a signal sent from one connection and received on another, needs
rows that are really committed. A module that uses ``world`` also uses ``clean`` (``pytestmark``),
so each test starts with none of the earlier tests' onboardings and the module leaves none behind.
The seed scripts are applied first (they are safe to run again).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest_asyncio
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID, normalize_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from tests.integration.helpers import client, db  # noqa: F401  (fixtures for every integration test)
from tests.sql_files import scripts, statements

SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"


@dataclass
class World:
    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]
    customer_type: uuid.UUID
    version: uuid.UUID
    tenant: uuid.UUID  # every onboarding of the world is in this customer tenant
    created: list[uuid.UUID]

    async def case(self, *, wake: str | None = None, status: str = "active") -> uuid.UUID:
        """A committed onboarding, with an optional wake-up ("-1 minute", "1 hour")."""
        uid = uuid.uuid4()
        wake_sql = f"now() + interval '{wake}'" if wake else "NULL"
        async with self.engine.begin() as conn:
            await conn.exec_driver_sql(
                "INSERT INTO runtime.onboarding_case (uid, created_by, updated_by, tenant_uid, "
                "owning_tenant_uid, opportunity_id, customer_type_uid, workflow_version_uid, "
                "status, next_wake_up) "
                f"VALUES ('{uid}', '{SYSTEM}', '{SYSTEM}', '{self.tenant}', "
                f"'{PROVIDER_SOLUTIONS_TENANT_UID}', 'claim-{uid}', "
                f"'{self.customer_type}', '{self.version}', '{status}', {wake_sql})"
            )
        self.created.append(uid)
        return uid

    async def event(
        self,
        case: uuid.UUID,
        *,
        status: str = "new",
        received: str = "0 seconds",
        notify: bool = False,
    ) -> uuid.UUID:
        """A committed inbox row, as the listener leaves it. ``notify`` also sends the signal."""
        uid = uuid.uuid4()
        async with self.engine.begin() as conn:
            await conn.exec_driver_sql(
                "INSERT INTO runtime.event_inbox (uid, created_by, updated_by, tenant_uid, "
                "dedupe_key, event_type, source, status, onboarding_case_uid, received_at, "
                "payload) "
                f"VALUES ('{uid}', '{SYSTEM}', '{SYSTEM}', '{self.tenant}', 'claim:{uid}', "
                "'portal.customer.signed_in', "
                f"'portal', '{status}', '{case}', now() - interval '{received}', "
                "'{\"subject\": {}}'::jsonb)"
            )
            if notify:
                await conn.exec_driver_sql(f"SELECT pg_notify('workflow_inbox', '{uid}')")
        return uid

    async def forget(self) -> None:
        async with self.engine.begin() as conn:
            ids = ", ".join(f"'{u}'" for u in self.created) or "NULL"
            for table in (
                "task",
                "outbox_action",
                "workflow_step_instance",
                "onboarding_case_value",
                "onboarding_case_decision",
                "external_ref",
                "evaluation_log",
                "event_inbox",
            ):
                await conn.exec_driver_sql(
                    f"DELETE FROM runtime.{table} WHERE onboarding_case_uid IN ({ids})"
                )
            await conn.exec_driver_sql(f"DELETE FROM runtime.onboarding_case WHERE uid IN ({ids})")
            await conn.exec_driver_sql(
                f"DELETE FROM runtime.tenant_id WHERE tenant_uid = '{self.tenant}'"
            )
        self.created.clear()


@pytest_asyncio.fixture(scope="module")
async def world(database_url: str) -> AsyncIterator[World]:
    engine = create_async_engine(normalize_url(database_url))
    async with engine.begin() as conn:
        for path in scripts():
            for statement in statements(path.read_text(encoding="utf-8")):
                await conn.exec_driver_sql(statement)
    async with engine.connect() as conn:
        customer_type = (
            await conn.exec_driver_sql(
                "SELECT uid FROM config.customer_type WHERE customer_type_key = 'gpo'"
            )
        ).scalar_one()
        version = (
            await conn.exec_driver_sql(
                "SELECT v.uid FROM config.workflow_version v JOIN config.workflow w "
                "ON w.uid = v.workflow_uid WHERE w.workflow_key = 'provider_solutions'"
            )
        ).scalar_one()
    async with engine.begin() as conn:
        tenant = (
            await conn.exec_driver_sql(
                "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                "VALUES ('WORLD_TEST', 'external', 'World test') "
                "ON CONFLICT (tenant_code) DO UPDATE SET name = EXCLUDED.name RETURNING uid"
            )
        ).scalar_one()
    w = World(
        engine,
        async_sessionmaker(engine, expire_on_commit=False),
        customer_type,
        version,
        tenant,
        [],
    )
    yield w
    await w.forget()
    async with engine.begin() as conn:
        await conn.exec_driver_sql("DELETE FROM onboard.tenant WHERE tenant_code = 'WORLD_TEST'")
    await engine.dispose()


@pytest_asyncio.fixture
async def clean(world: World) -> AsyncIterator[None]:
    """Each test starts with none of the earlier tests' onboardings waiting."""
    await world.forget()
    yield
