"""Committed data for the tests that need two connections to see the same rows.

A lock between two workers, or a signal sent from one connection and received on another, needs
rows that are really committed. A module that uses ``world`` also uses ``clean`` (``pytestmark``),
so each test starts with none of the earlier tests' onboardings and the module leaves none behind.
The seed scripts are applied first (they are safe to run again).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass

import pytest
import pytest_asyncio
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID, normalize_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config_client import use as use_catalog
from app.identity import use as use_identity
from itests.helpers import SERVICE_SETTINGS, STAFF_KEYS, client, db, remember_baseline  # noqa: F401  (fixtures for every test)
from testing.fake_configurator_service import FakeConfiguratorService
from testing.fake_user_service import FakeUserService
from testing.services import ServiceUrls, running_services
from testing.sql_files import SCRIPTS_DIR, scripts, statements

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


@pytest_asyncio.fixture(scope="session")
async def published(fresh_workflow_schema: str) -> AsyncIterator[AsyncEngine]:
    """The V2 workflow, seeded and published, COMMITTED once for the whole run.

    case-service and user-service run as their own processes and read the database through their
    own connections, so the published workflow (which every new case is pinned to) must be
    committed for them to see it. A published version cannot be changed, so the run starts from
    empty schemas (``fresh_workflow_schema``). Each test then works in a transaction that is rolled
    back (see ``db`` in ``helpers``); what the services commit is removed after each test.
    """
    engine = create_async_engine(normalize_url(fresh_workflow_schema))
    async with engine.begin() as conn:
        for path in [*scripts(), *sorted((SCRIPTS_DIR / "v2").glob("*.sql"))]:
            for statement in statements(path.read_text(encoding="utf-8")):
                await conn.exec_driver_sql(statement)
    await remember_baseline(engine)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
def services(published: AsyncEngine, fresh_workflow_schema: str) -> Iterator[ServiceUrls]:
    """The real user-service and case-service, started once for the run (see testing/services)."""
    with running_services(fresh_workflow_schema) as urls:
        SERVICE_SETTINGS.update(
            case_service_url=urls.case_url,
            case_service_token=urls.case_token,
            user_service_url=urls.user_url,
            user_service_token=urls.user_token,
        )
        STAFF_KEYS["case-service"] = urls.case_staff_token
        yield urls
    SERVICE_SETTINGS.clear()
    STAFF_KEYS.clear()


@pytest_asyncio.fixture(scope="module")
async def world(database_url: str) -> AsyncIterator[World]:
    engine = create_async_engine(normalize_url(database_url))
    async with engine.begin() as conn:
        # Reference data only. A case needs a workflow version, not a workflow: a small draft of its
        # own, so no committed step or action is left behind (a database with actions that have no
        # queue cannot be taken back to an earlier migration, which a fresh test run does).
        for path in scripts():
            for statement in statements(path.read_text(encoding="utf-8")):
                await conn.exec_driver_sql(statement)
        await conn.exec_driver_sql(
            "INSERT INTO config.workflow "
            "(created_by, updated_by, workflow_key, name, config_scope, description) "
            f"VALUES ('{SYSTEM}', '{SYSTEM}', 'world_test', 'World test', 'provider', 'x') "
            "ON CONFLICT (workflow_key) DO NOTHING"
        )
        await conn.exec_driver_sql(
            "INSERT INTO config.workflow_version "
            "(created_by, updated_by, workflow_uid, version_no, status) "
            f"SELECT '{SYSTEM}', '{SYSTEM}', w.uid, 1, 'draft' FROM config.workflow w "
            "WHERE w.workflow_key = 'world_test' "
            "ON CONFLICT (workflow_uid, version_no) DO NOTHING"
        )
        # an event the invitation sender raises (the V2 seed defines it too)
        await conn.exec_driver_sql(
            "INSERT INTO config.event_definition "
            "(created_by, updated_by, event_type, source_system, correlation_path, description) "
            f"VALUES ('{SYSTEM}', '{SYSTEM}', 'okta.invitation.sent', 'okta', "
            "'$.onboarding_id', 'x') ON CONFLICT (event_type) DO NOTHING"
        )
        # one step, for the tests that need a step instance (an action row belongs to one)
        await conn.exec_driver_sql(
            "INSERT INTO config.workflow_step (created_by, updated_by, workflow_version_uid, "
            "step_key, code, name, scope, who, done_when, group_label, position, description, "
            "documents) "
            f"SELECT '{SYSTEM}', '{SYSTEM}', v.uid, 'world_step', 'S01', 'World step', "
            "'onboarding', '{system}', '{\"fact\": \"never\"}'::jsonb, 'Step 1', 1, 'x', "
            "'[]'::jsonb "
            "FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid "
            "WHERE w.workflow_key = 'world_test' "
            "ON CONFLICT (workflow_version_uid, step_key) DO NOTHING"
        )
    async with engine.connect() as conn:
        customer_type = (
            await conn.exec_driver_sql(
                "SELECT uid FROM config.customer_type WHERE customer_type_key = 'gpo'"
            )
        ).scalar_one()
        version = (
            await conn.exec_driver_sql(
                "SELECT v.uid FROM config.workflow_version v JOIN config.workflow w "
                "ON w.uid = v.workflow_uid WHERE w.workflow_key = 'world_test'"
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
    # the user-service stand-in reads the same tables, with no transaction held open
    identity_conn = await engine.connect()
    await identity_conn.execution_options(isolation_level="AUTOCOMMIT")
    use_identity(FakeUserService(identity_conn))
    use_catalog(FakeConfiguratorService(identity_conn))  # the configurator-service's stand-in
    yield w
    use_identity(None)
    use_catalog(None)
    await identity_conn.close()
    await w.forget()
    async with engine.begin() as conn:
        await conn.exec_driver_sql("DELETE FROM onboard.tenant WHERE tenant_code = 'WORLD_TEST'")
        await conn.exec_driver_sql(
            "DELETE FROM config.workflow_step WHERE workflow_version_uid IN "
            "(SELECT v.uid FROM config.workflow_version v JOIN config.workflow w "
            "ON w.uid = v.workflow_uid WHERE w.workflow_key = 'world_test')"
        )
        await conn.exec_driver_sql(
            "DELETE FROM config.workflow_version WHERE workflow_uid IN "
            "(SELECT uid FROM config.workflow WHERE workflow_key = 'world_test')"
        )
        await conn.exec_driver_sql("DELETE FROM config.workflow WHERE workflow_key = 'world_test'")
    await engine.dispose()


@pytest_asyncio.fixture
async def clean(world: World) -> AsyncIterator[None]:
    """Each test starts with none of the earlier tests' onboardings waiting."""
    await world.forget()
    yield
