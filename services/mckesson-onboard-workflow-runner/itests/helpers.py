"""Helpers and fixtures shared by the integration tests.

``db`` and ``client`` need a ``published`` fixture: each test module provides its own (the V2
workflow, see ``test_workflow_v2.py``). The events are in the canonical input format
(``app.schemas.EventIn``). Each test works inside a savepoint that is rolled back.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest_asyncio
from mckesson_db.permission_matrix import VIEW_ALL_IN_TENANT
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)
from workflow_engine.rules import RuleEvaluator

from app.adapters.factory import default_adapters
from app.callers import BFF_CUSTOMER, BFF_INTERNAL, EVENT_SOURCE, TIMER_LISTENER
from app.clients import (
    CaseServiceClient,
    OnboardingSettingsClient,
    ServiceClients,
    UserServiceClient,
)
from app.config import Settings
from app.config_client import use as use_catalog
from app.db import get_session
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from app.identity import UserServiceClient as IdentityClient
from app.identity import use as use_identity
from app.main import create_app
from app.permissions import ACT, RETRY, RUNNER, VIEW
from app.repository.view import ViewRepository  # noqa: F401
from app.runtime.actions import ActionFactory
from app.runtime.claim import pending_events
from app.runtime.evaluation import evaluate_onboarding
from testing.fake_configurator_service import FakeConfiguratorService

EMAIL = "dr.patel@example.com"

# The URLs and keys of the running services (filled by the ``services`` fixture): the runner is
# built with them, and clean() empties what they commit.
SERVICE_SETTINGS: dict[str, str] = {}
# The staff BFF's own keys of the services (the onboarding settings are saved through case-service
# with
# it); not a runner setting, so apart from SERVICE_SETTINGS.
STAFF_KEYS: dict[str, str] = {}


def live_clients() -> ServiceClients:
    """Clients of the services the ``services`` fixture started."""
    return ServiceClients(
        CaseServiceClient(
            SERVICE_SETTINGS["case_service_url"], SERVICE_SETTINGS["case_service_token"]
        ),
        UserServiceClient(
            SERVICE_SETTINGS["user_service_url"], SERVICE_SETTINGS["user_service_token"]
        ),
    )


_CLIENTS: dict[str, OnboardingSettingsClient] = {}


def settings_client() -> OnboardingSettingsClient:
    """The onboarding settings as the runner reads them from the running case-service, with no cache
    (a test that saves a setting sees it at once; the cache has its own unit tests)."""
    url = SERVICE_SETTINGS["case_service_url"]
    if url not in _CLIENTS:
        _CLIENTS[url] = OnboardingSettingsClient(
            url, SERVICE_SETTINGS["case_service_token"], cache_seconds=0.0
        )
    return _CLIENTS[url]


# the tenants and users the seed (and the migrations) made: ``clean`` leaves exactly these
BASELINE: dict[str, list[str]] = {}


async def remember_baseline(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        BASELINE["tenants"] = [
            str(r[0]) for r in await conn.exec_driver_sql("SELECT uid FROM onboard.tenant")
        ]
        BASELINE["users"] = [
            str(r[0]) for r in await conn.exec_driver_sql('SELECT uid FROM onboard."user"')
        ]


def _in(uids: list[str]) -> str:
    return ", ".join(f"'{u}'" for u in uids) or "NULL"


async def clean(engine: AsyncEngine) -> None:
    """Remove what the services committed for a test: the onboardings (and everything that hangs on
    them), and the tenants and users made for them. What the seed made stays. Runs with no other
    connection open on these tables, so ``TRUNCATE`` is safe."""
    async with engine.begin() as conn:
        tables = [
            r[0]
            for r in await conn.exec_driver_sql(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'runtime'"
            )
        ]
        if tables:
            listed = ", ".join(f"runtime.{t}" for t in tables)
            await conn.exec_driver_sql(f"TRUNCATE {listed} CASCADE")
        new_users = f'(SELECT uid FROM onboard."user" WHERE uid NOT IN ({_in(BASELINE["users"])}))'
        for table in ("user_group", "user_tenant", "user_addon_info"):
            await conn.exec_driver_sql(f"DELETE FROM onboard.{table} WHERE user_uid IN {new_users}")
        await conn.exec_driver_sql(
            f'DELETE FROM onboard."user" WHERE uid NOT IN ({_in(BASELINE["users"])})'
        )
        await conn.exec_driver_sql(
            f"DELETE FROM onboard.tenant WHERE uid NOT IN ({_in(BASELINE['tenants'])})"
        )


START = "salesforce.opportunity.secure_voc"


def key() -> str:
    return f"test:{uuid.uuid4()}"


def start_event(opportunity: str = "006-4411", **overrides: Any) -> dict[str, Any]:
    """The start event of the hero customer, in the canonical format."""
    event: dict[str, Any] = {
        "event_type": START,
        "dedupe_key": key(),
        "occurred_at": "2026-11-28T09:30:00Z",
        "subject": {"opportunity_id": opportunity},
        "customer_type": "independent_pharmacy",
        "tenant": {"name": "Patel Ophthalmology", "salesforce_account_id": f"001-{opportunity}"},
        "contact": {"email": EMAIL, "first_name": "Amit", "last_name": "Patel"},
        "values": {
            "specialty": "ophthalmology",
            "est_drug_spend": 1250000,
            "services": ["technology"],
            "location_count": 3,
            "existing_customer": False,
            "primary_contact_email": EMAIL,
        },
        "data": {"source_name": "Patel Ophthalmology"},
    }
    event.update(overrides)
    return event


def event(event_type: str, subject: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"event_type": event_type, "dedupe_key": key(), "subject": subject, **extra}


# The McKesson (super) tenant: a caller in it sees every case. The shared test client is one, so
# the tests of the routes do not each name a scope; test_tenant_scope.py tests the scoping itself.
TEST_TOKEN = "test-service-token-0123456789"  # the staff BFF's key, sent by build_client
EVENT_TOKEN = "test-event-source-key-0123456789"  # the system callers' key
TIMER_TOKEN = "test-timer-listener-key-0123456789"  # the timer-listener's key
CUSTOMER_TOKEN = "test-bff-customer-key-0123456789"  # the customer BFF's key
CALLER_KEYS = {
    BFF_INTERNAL: TEST_TOKEN,
    EVENT_SOURCE: EVENT_TOKEN,
    TIMER_LISTENER: TIMER_TOKEN,
    BFF_CUSTOMER: CUSTOMER_TOKEN,
}
SYSTEM_CALLERS = (EVENT_SOURCE, TIMER_LISTENER, BFF_CUSTOMER)  # no person: no actor header
TEST_ACTOR = "00000000-0000-0000-0002-000000000001"  # the seeded dev user: the person the BFF names
ALL_PERMISSIONS = frozenset(
    {*VIEW, *ACT, *RETRY, *RUNNER}
)  # what the test person holds unless a test says otherwise
# With no task role of their own, the test person completes tasks as a lead who sees every case
# does, and may give the release answer. Added to TEST_ACTOR only, with the default permissions.
TEST_ACTOR_EXTRA = frozenset({VIEW_ALL_IN_TENANT, "case.release"})
SUPER_SCOPE = "00000000-0000-0000-0000-000000010000"


def build_client(
    db: AsyncConnection,
    action_factory: ActionFactory | None = None,
    scope: str | None = SUPER_SCOPE,
    caller: str = BFF_INTERNAL,
    permissions: frozenset[str] = ALL_PERMISSIONS,
    actor: str | None = TEST_ACTOR,
    also_permitted: frozenset[str] = frozenset(),
    **settings: Any,
) -> httpx.AsyncClient:
    """A client of the app over ``db``. ``scope`` is sent as ``X-Tenant-Scope`` (None: no header,
    which is how a caller that forgot it looks). ``caller`` picks whose key it sends: the staff BFF
    (the default) or ``EVENT_SOURCE``, a system caller (Salesforce, Okta), which sends no scope."""
    # The service refuses every call without its token, so a client sends one unless the test
    # chooses its own token (then it sends none by itself and the test sets the header).
    for name, value in SERVICE_SETTINGS.items():
        settings.setdefault(name, value)
    own_tokens = "service_tokens" in settings
    settings.setdefault("service_tokens", dict(CALLER_KEYS))
    app = create_app(
        Settings(database_url="postgresql://unused@localhost/none", **settings),
        action_factory=action_factory,
    )

    async def session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as s:
            try:
                yield s
            except BaseException:
                await s.rollback()
                raise

    async def held(user_uid: uuid.UUID) -> frozenset[str]:
        if str(user_uid) == TEST_ACTOR and permissions == ALL_PERMISSIONS:
            return permissions | TEST_ACTOR_EXTRA
        return permissions if str(user_uid) in {TEST_ACTOR, *also_permitted} else frozenset()

    app.state.permission_loader = held  # the database lookup has its own test (test_permissions)
    app.dependency_overrides[get_session] = session
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={
            **({} if scope is None else {"X-Tenant-Scope": scope}),
            **({} if actor is None or caller in SYSTEM_CALLERS else {"X-Actor-Uid": actor}),
            **({} if own_tokens else {"X-Service-Token": CALLER_KEYS[caller]}),
        },
    )


@asynccontextmanager
async def committed_change(engine: AsyncEngine, do: str, undo: str) -> AsyncIterator[None]:
    """Run ``do`` COMMITTED for the length of the block, then ``undo``. The services read the
    database through their own connections, so what the test's rolled-back connection writes is
    invisible to them: a test that wants a service to see a different seed commits it here."""
    async with engine.begin() as conn:
        await conn.exec_driver_sql(do)
    try:
        yield
    finally:
        async with engine.begin() as conn:
            await conn.exec_driver_sql(undo)


@pytest_asyncio.fixture
async def db(published: AsyncEngine, services: object) -> AsyncIterator[AsyncConnection]:
    """One connection in a transaction that is rolled back at the end of the test. What the
    services commit meanwhile (the tenant, the case, its records) is removed after it.

    People and tenants are the real user-service's (the runner's identity client points at it);
    the workflow definition comes from the configurator-service's stand-in, which answers from this
    connection (see ``testing.fake_configurator_service``)."""
    async with published.connect() as conn:
        outer = await conn.begin()
        use_identity(
            IdentityClient.from_config(
                base_url=SERVICE_SETTINGS["user_service_url"],
                service_token=SERVICE_SETTINGS["user_service_token"],
            )
        )
        use_catalog(FakeConfiguratorService(conn))
        yield conn
        use_identity(None)
        use_catalog(None)
        if outer.is_active:
            await outer.rollback()
    await clean(published)


@pytest_asyncio.fixture
async def client(db: AsyncConnection) -> AsyncIterator[httpx.AsyncClient]:
    async with build_client(db) as c:
        yield c


async def one(db: AsyncConnection, sql: str) -> Any:
    return (await db.exec_driver_sql(sql)).scalar_one()


async def post(client: httpx.AsyncClient, body: dict[str, Any]) -> httpx.Response:
    return await client.post("/events", json=body)


async def evaluate(db: AsyncConnection, case: str, rules: RuleEvaluator | None = None) -> int:  # noqa: F811
    import uuid

    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        events = await pending_events(session, uuid.UUID(case))
        await evaluate_onboarding(
            session, uuid.UUID(case), events, rules, settings_source=settings_client()
        )
        await session.commit()
    return len(events)


# ------------------------------------------------------------ the controller writes its decision
async def rows(db: AsyncConnection, sql: str) -> list[tuple[Any, ...]]:  # noqa: F811
    return [tuple(r) for r in (await db.exec_driver_sql(sql)).all()]


async def step_status(db: AsyncConnection, case: str) -> dict[str, str]:  # noqa: F811
    found = await rows(
        db,
        "SELECT s.code, i.status FROM runtime.workflow_step_instance i "
        "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
        f"WHERE i.onboarding_case_uid = '{case}'",
    )
    return {code: status for code, status in found}


def sessions(conn: AsyncConnection) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
    )


async def settle(
    conn: AsyncConnection, case: str, rounds: int = 12, rules: RuleEvaluator | None = None
) -> None:
    """Evaluate and send, over and over, until nothing is left to do. ``rules``: the rule engine
    the controller asks (none: ``NoRules``)."""
    services = ExecutorServices(
        adapters=default_adapters("simulated", live_clients()), settings_source=settings_client()
    )
    for _ in range(rounds):
        processed = await evaluate(conn, case, rules)
        sent = (await scan_outbox(sessions(conn), default_factory(), services)).sent
        if processed == 0 and sent == 0:
            return
    raise AssertionError("the onboarding never settled")


async def post_and_settle(
    client: httpx.AsyncClient, conn: AsyncConnection, body: dict[str, Any]
) -> dict[str, Any]:
    """Send a start event, then run S01 (evaluate and send) until it settles. Returns the response.

    The start event no longer creates the contact's user, the accounts, the values, the numbers or
    the outside ids: S01's ``onboard.*`` operations do (the cut-over). A test that asserts one of
    those records starts the onboarding with this."""
    response = await post(client, body)
    assert response.status_code == 202, response.text
    result: dict[str, Any] = response.json()
    await settle(conn, str(result["onboarding_case_uid"]))
    return result


async def start_and_settle(
    client: httpx.AsyncClient,
    conn: AsyncConnection,
    opportunity: str = "006-4411",
    **overrides: Any,
) -> dict[str, Any]:
    """``post_and_settle`` of the hero customer's start event (see ``start_event``)."""
    return await post_and_settle(client, conn, start_event(opportunity, **overrides))
