"""Helpers and fixtures shared by the integration tests.

``db`` and ``client`` need a ``published`` fixture: each test module provides its own (the V2
workflow, see ``test_workflow_v2.py``). The events are in the canonical input format
(``app.schemas.EventIn``). Each test works inside a savepoint that is rolled back.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
)
from workflow_engine.rules import RuleEvaluator

from app.adapters.factory import default_adapters
from app.callers import BFF_CUSTOMER, BFF_INTERNAL, EVENT_SOURCE, TIMER_LISTENER
from app.config import Settings
from app.config_client import use as use_catalog
from app.db import get_session
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from app.identity import use as use_identity
from app.main import create_app
from app.permissions import ACT, RETRY, RUNNER, VIEW
from app.repository.view import ViewRepository  # noqa: F401
from app.runtime.actions import ActionFactory
from app.runtime.claim import pending_events
from app.runtime.evaluation import evaluate_onboarding
from testing.fake_configurator_service import FakeConfiguratorService
from testing.fake_user_service import FakeUserService

EMAIL = "dr.patel@example.invalid"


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


@pytest_asyncio.fixture
async def db(published: AsyncConnection) -> AsyncIterator[AsyncConnection]:
    savepoint = await published.begin_nested()
    # The customer tenant and its contact are made by the user-service; here its stand-in writes
    # the same tables on this connection, so the test sees them and they are rolled back with it.
    use_identity(FakeUserService(published))
    use_catalog(FakeConfiguratorService(published))
    yield published
    use_identity(None)
    use_catalog(None)
    if savepoint.is_active:
        await savepoint.rollback()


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
        await evaluate_onboarding(session, uuid.UUID(case), events, rules)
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
    services = ExecutorServices(adapters=default_adapters("simulated"))
    for _ in range(rounds):
        processed = await evaluate(conn, case, rules)
        sent = (await scan_outbox(sessions(conn), default_factory(), services)).sent
        if processed == 0 and sent == 0:
            return
    raise AssertionError("the onboarding never settled")
