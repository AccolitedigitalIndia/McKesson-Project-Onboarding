"""The event listener against a database that has the Provider Solutions workflow, published.

The events are in the canonical input format (app.schemas.EventIn). The seed scripts and the
publish script run once, inside a transaction that is never committed; each test then works inside
a savepoint that is rolled back. So the database is left as it was, and a test sees the published
version without the draft being published for the others.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest_asyncio
import structlog
from mckesson_db import normalize_url
from mckesson_db.workflow_constants import EventActionType
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, create_async_engine

from app.config import Settings
from app.db import get_session
from app.main import create_app
from app.runtime.actions import ActionExecutor, ActionFactory, Context
from app.tenant_code import tenant_code_for
from tests.sql_files import SCRIPTS_DIR, scripts, statements

SYSTEM_USER = "ffffffff-ffff-ffff-ffff-ffffffffffff"
DEV_APPROVER = "00000000-0000-0000-0002-000000000001"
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


@pytest_asyncio.fixture(scope="module")
async def published(database_url: str) -> AsyncIterator[AsyncConnection]:
    engine = create_async_engine(normalize_url(database_url))
    async with engine.connect() as conn:
        outer = await conn.begin()
        for path in [*scripts(), SCRIPTS_DIR / "publish" / "090_publish.sql"]:
            for statement in statements(path.read_text(encoding="utf-8")):
                await conn.exec_driver_sql(statement)
        yield conn
        await outer.rollback()
    await engine.dispose()


@pytest_asyncio.fixture
async def db(published: AsyncConnection) -> AsyncIterator[AsyncConnection]:
    savepoint = await published.begin_nested()
    yield published
    if savepoint.is_active:
        await savepoint.rollback()


# The McKesson (super) tenant: a caller in it sees every case. The shared test client is one, so
# the tests of the routes do not each name a scope; test_tenant_scope.py tests the scoping itself.
SUPER_SCOPE = "00000000-0000-0000-0000-000000010000"


def build_client(
    db: AsyncConnection,
    action_factory: ActionFactory | None = None,
    scope: str | None = SUPER_SCOPE,
    **settings: Any,
) -> httpx.AsyncClient:
    """A client of the app over ``db``. ``scope`` is sent as ``X-Tenant-Scope`` (None: no header,
    which is how a system caller and a caller that forgot it look)."""
    app = create_app(
        Settings(
            database_url="postgresql://unused@localhost/none",
            **{"allow_unauthenticated": settings.get("service_token") is None, **settings},
        ),
        action_factory=action_factory,
    )

    async def session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as s:
            try:
                yield s
            except BaseException:
                await s.rollback()
                raise

    app.dependency_overrides[get_session] = session
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={} if scope is None else {"X-Tenant-Scope": scope},
    )


@pytest_asyncio.fixture
async def client(db: AsyncConnection) -> AsyncIterator[httpx.AsyncClient]:
    async with build_client(db) as c:
        yield c


async def one(db: AsyncConnection, sql: str) -> Any:
    return (await db.exec_driver_sql(sql)).scalar_one()


async def post(client: httpx.AsyncClient, body: dict[str, Any]) -> httpx.Response:
    return await client.post("/events", json=body)


async def started(client: httpx.AsyncClient, opportunity: str) -> str:
    """Start an onboarding and return its case uid."""
    response = await post(client, start_event(opportunity))
    assert response.status_code == 202, response.text
    return str(response.json()["onboarding_case_uid"])


async def initialised(client: httpx.AsyncClient, case: str) -> None:
    """S01's last action succeeding (the records are valid), as its event: S02 starts only after
    it. For a test that needs S02 without running S01's actions (tested with the executor)."""
    body = event("onboard.records.validated", {"onboarding_id": case}, status="passed")
    response = await post(client, body)
    assert response.status_code == 202, response.text


# ---------------------------------------------------------------- the start event
async def test_the_start_event_creates_the_onboarding_on_the_published_version(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    response = await post(client, start_event())
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "accepted" and body["started"] is True
    case = uuid.UUID(body["onboarding_case_uid"])
    found = (
        await db.exec_driver_sql(
            "SELECT c.opportunity_id, c.status, ct.customer_type_key, v.status, v.version_no, "
            "c.created_by::text FROM runtime.onboarding_case c "
            "JOIN config.customer_type ct ON ct.uid = c.customer_type_uid "
            "JOIN config.workflow_version v ON v.uid = c.workflow_version_uid "
            f"WHERE c.uid = '{case}'"
        )
    ).one()
    assert tuple(found) == (
        "006-4411",
        "active",
        "independent_pharmacy",
        "published",
        1,
        SYSTEM_USER,
    )
    history = (
        await db.exec_driver_sql(
            "SELECT from_status, to_status, changed_by FROM runtime.onboarding_status_history "
            f"WHERE onboarding_case_uid = '{case}'"
        )
    ).all()
    assert [tuple(h) for h in history] == [(None, "active", "system")]
    ref = (
        await db.exec_driver_sql(
            "SELECT system, external_id FROM runtime.external_ref "
            f"WHERE onboarding_case_uid = '{case}'"
        )
    ).all()
    assert [tuple(r) for r in ref] == [("salesforce", "006-4411")]


async def test_the_whole_envelope_is_kept_in_the_inbox(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = (await post(client, start_event())).json()
    row = (
        await db.exec_driver_sql(
            "SELECT status, event_type, source, external_system, external_id, "
            "onboarding_case_uid::text, payload FROM runtime.event_inbox "
            f"WHERE uid = '{body['inbox_uid']}'"
        )
    ).one()
    status, event_type, source, ext_system, ext_id, case, payload = tuple(row)
    assert (status, event_type, source, ext_system, ext_id) == (
        "new",
        START,
        "salesforce",
        "opportunity",
        "006-4411",
    )
    assert case == body["onboarding_case_uid"]
    assert payload["subject"] == {"opportunity_id": "006-4411"}
    assert payload["customer_type"] == "independent_pharmacy"
    assert payload["values"]["specialty"] == "ophthalmology"
    assert payload["data"] == {"source_name": "Patel Ophthalmology"}
    assert payload["occurred_at"].startswith("2026-11-28T09:30:00")
    assert "event_type" not in payload and "dedupe_key" not in payload


async def test_values_become_version_1_of_the_onboarding_values(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-4410")
    values = (
        await db.exec_driver_sql(
            "SELECT f.field_key, v.version_no, v.value_text, v.value_numeric::text, "
            "v.value_boolean, v.value_json::text, v.source, v.source_system, v.validation_status, "
            "v.is_current FROM runtime.onboarding_case_value v "
            "JOIN config.data_field f ON f.uid = v.data_field_uid "
            f"WHERE v.onboarding_case_uid = '{case}' ORDER BY f.field_key"
        )
    ).all()
    by_key: dict[str, tuple[Any, ...]] = {r[0]: tuple(r[1:]) for r in values}
    assert set(by_key) == {
        "est_drug_spend",
        "existing_customer",
        "location_count",
        "primary_contact_email",
        "services",
        "specialty",
    }
    assert by_key["specialty"][1] == "ophthalmology"
    assert by_key["est_drug_spend"][2] == "1250000"
    assert by_key["existing_customer"][3] is False
    assert by_key["services"][4] == '["technology"]'
    assert by_key["primary_contact_email"][1] == EMAIL
    assert {(v[0], v[5], v[6], v[7], v[8]) for v in by_key.values()} == {
        (1, "sales", "salesforce", "pending", True)
    }


async def test_a_start_event_may_have_no_values(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    response = await post(client, start_event("006-4409", values={}))
    assert response.status_code == 202 and response.json()["started"] is True
    count = await one(
        db,
        "SELECT count(*) FROM runtime.onboarding_case_value "
        f"WHERE onboarding_case_uid = '{response.json()['onboarding_case_uid']}'",
    )
    assert count == 0


async def test_the_same_dedupe_key_is_accepted_once(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = start_event()
    first = await post(client, body)
    again = await post(client, body)
    assert (first.status_code, again.status_code) == (202, 200)
    assert again.json()["status"] == "duplicate" and again.json()["started"] is False
    assert again.json()["inbox_uid"] == first.json()["inbox_uid"]
    assert again.json()["onboarding_case_uid"] == first.json()["onboarding_case_uid"]
    dedupe = body["dedupe_key"]
    assert (
        await one(db, f"SELECT count(*) FROM runtime.event_inbox WHERE dedupe_key = '{dedupe}'")
        == 1
    )


async def test_the_same_opportunity_under_a_new_key_does_not_start_a_second_onboarding(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    first = (await post(client, start_event("006-7001"))).json()
    second = (await post(client, start_event("006-7001"))).json()
    assert second["started"] is False and second["status"] == "accepted"
    assert second["onboarding_case_uid"] == first["onboarding_case_uid"]
    sql = "SELECT count(*) FROM runtime.onboarding_case WHERE opportunity_id = '006-7001'"
    assert await one(db, sql) == 1
    values = (
        "SELECT count(*) FROM runtime.onboarding_case_value "
        f"WHERE onboarding_case_uid = '{first['onboarding_case_uid']}' AND version_no = 1"
    )
    assert await one(db, values) == 6, "the values are written once"


# ---------------------------------------------------------------- a start event that cannot start
async def test_a_start_event_needs_an_opportunity_subject_and_a_customer_type(
    client: httpx.AsyncClient,
) -> None:
    by_case = await post(client, start_event(subject={"onboarding_id": str(uuid.uuid4())}))
    assert by_case.status_code == 422 and by_case.json()["error"]["code"] == "subject_not_allowed"
    body = start_event()
    del body["customer_type"]
    missing = await post(client, body)
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "customer_type_required"


async def test_an_unknown_customer_type_is_refused_and_nothing_is_kept(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = start_event(customer_type="space_agency")
    response = await post(client, body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_customer_type"
    dedupe = body["dedupe_key"]
    assert (
        await one(db, f"SELECT count(*) FROM runtime.event_inbox WHERE dedupe_key = '{dedupe}'")
        == 0
    )
    assert await one(db, "SELECT count(*) FROM runtime.onboarding_case") == 0


async def test_values_that_are_not_data_fields_of_their_type_refuse_the_whole_event(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = start_event(
        values={"specialty": "ophthalmology", "not_a_field": 1, "location_count": "3"}
    )
    response = await post(client, body)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_values"
    assert "not_a_field" in error["message"] and "location_count" in error["message"]
    assert "ophthalmology" not in error["message"], "values are never echoed"
    dedupe = body["dedupe_key"]
    assert (
        await one(db, f"SELECT count(*) FROM runtime.event_inbox WHERE dedupe_key = '{dedupe}'")
        == 0
    )
    assert await one(db, "SELECT count(*) FROM runtime.onboarding_case") == 0


async def test_without_an_assigned_published_workflow_the_start_is_refused(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    await db.exec_driver_sql("UPDATE config.workflow_for_customer_type SET status = 'retired'")
    response = await post(client, start_event())
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "no_workflow"
    assert await one(db, "SELECT count(*) FROM runtime.onboarding_case") == 0


# ------------------------------------------------------- other events find their onboarding
async def test_an_event_finds_its_onboarding_by_the_opportunity_id(
    client: httpx.AsyncClient,
) -> None:
    case = await started(client, "006-4412")
    response = await post(
        client, event("salesforce.account.number_returned", {"opportunity_id": "006-4412"})
    )
    assert response.status_code == 202
    assert response.json()["onboarding_case_uid"] == case and response.json()["started"] is False


async def test_an_event_finds_its_onboarding_by_the_case_id(client: httpx.AsyncClient) -> None:
    case = await started(client, "006-4413")
    response = await post(client, event("portal.customer.signed_in", {"onboarding_id": case}))
    assert response.json()["onboarding_case_uid"] == case


async def test_an_event_finds_its_onboarding_by_an_external_ref(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-4414")
    await db.exec_driver_sql(
        "INSERT INTO runtime.external_ref (created_by, updated_by, tenant_uid, "
        "onboarding_case_uid, system, external_id) "
        f"SELECT '{SYSTEM_USER}', '{SYSTEM_USER}', tenant_uid, uid, 'docusign', "
        f"'env-8812' FROM runtime.onboarding_case WHERE uid = '{case}'"
    )
    ref = {"external_ref": {"system": "docusign", "id": "env-8812"}}
    signed = {"document_type": "credit_application"}  # E09 records which form was signed
    found = await post(client, event("docusign.envelope.completed", ref, data=signed))
    assert found.json()["onboarding_case_uid"] == case
    other = {"external_ref": {"system": "hibcc", "id": "env-8812"}}
    elsewhere = await post(client, event("okta.invitation.bounced", other))
    assert elsewhere.json()["onboarding_case_uid"] is None, "the ref belongs to the docusign system"


async def test_an_event_for_an_onboarding_not_known_yet_is_stored_for_the_consumer(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    unknown_case = str(uuid.uuid4())
    for subject in ({"opportunity_id": "006-0000"}, {"onboarding_id": unknown_case}):
        response = await post(client, event("salesforce.account.setup_rejected", subject))
        assert response.status_code == 202 and response.json()["onboarding_case_uid"] is None
        status = await one(
            db,
            f"SELECT status FROM runtime.event_inbox WHERE uid = '{response.json()['inbox_uid']}'",
        )
        assert status == "new"


# ---------------------------------------------------------------- status
async def test_a_status_must_be_one_the_event_type_allows(client: httpx.AsyncClient) -> None:
    case = await started(client, "006-4417")
    subject = {"onboarding_id": case}
    credit = "salesforce.credit.decided"
    for bad in (None, "maybe"):
        extra = {} if bad is None else {"status": bad}
        response = await post(client, event(credit, subject, **extra))
        assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_status"
    good = await post(client, event(credit, subject, status="approved"))
    assert good.status_code == 202 and good.json()["onboarding_case_uid"] == case


async def test_an_event_type_without_statuses_takes_none(client: httpx.AsyncClient) -> None:
    case = await started(client, "006-4418")
    response = await post(
        client, event("portal.customer.signed_in", {"onboarding_id": case}, status="approved")
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "status_not_allowed"


# ---------------------------------------------------------------- refusals
async def test_an_unknown_event_type_is_refused(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = event("nothing.such.event", {"opportunity_id": "006-1"})
    response = await post(client, body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_event_type"
    dedupe = body["dedupe_key"]
    assert (
        await one(db, f"SELECT count(*) FROM runtime.event_inbox WHERE dedupe_key = '{dedupe}'")
        == 0
    )


async def test_a_malformed_subject_is_refused(client: httpx.AsyncClient) -> None:
    for subject in ({}, {"opportunity_id": "006-1", "onboarding_id": str(uuid.uuid4())}):
        response = await post(client, event("portal.customer.signed_in", subject))
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_error"


async def test_the_error_reference_is_the_request_id(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/events",
        json=event("nothing.such.event", {"opportunity_id": "006-1"}),
        headers={"x-request-id": "req-abc-123"},
    )
    assert response.headers["x-request-id"] == "req-abc-123"
    assert response.json()["error"]["reference"] == "req-abc-123"


# ---------------------------------------------------------------- the token
async def test_with_a_token_configured_a_caller_without_it_is_refused(db: AsyncConnection) -> None:
    token = "s" * 24
    async with build_client(db, service_token=token) as client:
        body = start_event("006-4420")
        assert (await client.post("/events", json=body)).status_code == 401
        allowed = await client.post("/events", json=body, headers={"X-Service-Token": token})
        assert allowed.status_code == 202


# ---------------------------------------------------------------- logging
async def test_the_logs_carry_ids_and_never_the_envelope(client: httpx.AsyncClient) -> None:
    with structlog.testing.capture_logs() as logs:
        response = await post(client, start_event("006-4421"))
    assert response.status_code == 202
    events = {entry["event"] for entry in logs}
    assert {"onboarding_started", "event_accepted"} <= events
    accepted = next(e for e in logs if e["event"] == "event_accepted")
    assert accepted["event_type"] == START and accepted["started"] is True
    assert accepted["onboarding_case_uid"] == response.json()["onboarding_case_uid"]
    assert "duration_ms" in accepted
    text = str(logs)
    for secret in (EMAIL, "ophthalmology", "1250000", "Patel Ophthalmology"):
        assert secret not in text


async def test_a_rejected_event_is_logged_as_a_warning_with_its_reason(
    client: httpx.AsyncClient,
) -> None:
    body = event("nothing.such.event", {"opportunity_id": "006-1"}, data={"secret": "do-not-log"})
    with structlog.testing.capture_logs() as logs:
        await post(client, body)
    rejected = next(e for e in logs if e["event"] == "event_rejected")
    assert rejected["log_level"] == "warning" and rejected["reason"] == "unknown_event_type"
    assert "do-not-log" not in str(logs)


# ----------------------------------------------------- what happens first is configuration
async def add_action(
    db: AsyncConnection,
    event_type: str,
    position: int,
    action_type: str,
    params: str = "{}",
    *,
    enabled: bool = True,
    status: str = "approved",
) -> None:
    """Edit config.event_prerequisite_action: the whole of "changing what happens for an event"."""
    approver = f"'{DEV_APPROVER}', now()" if status in ("approved", "published") else "NULL, NULL"
    await db.exec_driver_sql(
        "INSERT INTO config.event_prerequisite_action (created_by, updated_by, "
        "event_definition_uid, position, action_type, params, enabled, status, approved_by, "
        f"approved_at) SELECT '{SYSTEM_USER}', '{SYSTEM_USER}', d.uid, {position}, "
        f"'{action_type}', "
        f"'{params}'::jsonb, {str(enabled).lower()}, '{status}', {approver} "
        f"FROM config.event_definition d WHERE d.event_type = '{event_type}'"
    )


async def versions(
    db: AsyncConnection, case: str, field: str
) -> list[tuple[int, str | None, bool, str]]:
    found = (
        await db.exec_driver_sql(
            "SELECT v.version_no, v.value_text, v.is_current, v.source "
            "FROM runtime.onboarding_case_value v "
            "JOIN config.data_field f ON f.uid = v.data_field_uid "
            f"WHERE v.onboarding_case_uid = '{case}' AND f.field_key = '{field}' "
            "ORDER BY v.version_no"
        )
    ).all()
    return [tuple(r) for r in found]


async def test_a_new_row_changes_what_happens_with_no_deployment(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    """portal.value.changed has no actions, so a changed value is only stored. One INSERT into the
    table and the next such event records the value as a new version: no code, no restart."""
    case = await started(client, "006-5001")
    changed = event(
        "portal.value.changed",
        {"onboarding_id": case},
        values={"specialty": "retina"},
    )
    before = await post(client, changed)
    assert before.status_code == 202
    assert await versions(db, case, "specialty") == [(1, "ophthalmology", True, "sales")]

    await add_action(db, "portal.value.changed", 1, "record_values", '{"source": "customer"}')
    after = await post(
        client,
        event("portal.value.changed", {"onboarding_id": case}, values={"specialty": "retina"}),
    )
    assert after.status_code == 202
    assert await versions(db, case, "specialty") == [
        (1, "ophthalmology", False, "sales"),
        (2, "retina", True, "customer"),
    ]


async def test_the_same_value_again_is_not_a_new_version(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-5002")
    await add_action(db, "portal.value.changed", 1, "record_values", '{"source": "customer"}')
    for _ in range(2):
        await post(
            client,
            event("portal.value.changed", {"onboarding_id": case}, values={"specialty": "retina"}),
        )
    versions_seen = await versions(db, case, "specialty")
    assert [v[0] for v in versions_seen] == [1, 2], "retina twice is one new version, not two"


async def test_an_action_that_needs_an_onboarding_refuses_an_event_for_none(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    await add_action(db, "portal.value.changed", 1, "record_values", '{"source": "customer"}')
    body = event(
        "portal.value.changed", {"onboarding_id": str(uuid.uuid4())}, values={"specialty": "retina"}
    )
    response = await post(client, body)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "onboarding_not_found"
    dedupe = body["dedupe_key"]
    assert (
        await one(db, f"SELECT count(*) FROM runtime.event_inbox WHERE dedupe_key = '{dedupe}'")
        == 0
    )


async def test_the_kill_switch_stops_the_actions_of_an_event_at_once(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    await db.exec_driver_sql(
        "UPDATE config.event_prerequisite_action SET enabled = false "
        "WHERE event_definition_uid = (SELECT uid FROM config.event_definition "
        "WHERE event_type = 'salesforce.opportunity.secure_voc')"
    )
    response = await post(client, start_event("006-5003"))
    assert response.status_code == 202
    assert response.json()["started"] is False and response.json()["onboarding_case_uid"] is None
    sql = "SELECT count(*) FROM runtime.onboarding_case WHERE opportunity_id = '006-5003'"
    assert await one(db, sql) == 0


async def test_one_action_can_be_switched_off_on_its_own(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    await db.exec_driver_sql(
        "UPDATE config.event_prerequisite_action SET enabled = false "
        "WHERE action_type = 'record_values'"
    )
    response = await post(client, start_event("006-5009"))
    assert response.status_code == 202 and response.json()["started"] is True
    count = await one(
        db,
        "SELECT count(*) FROM runtime.onboarding_case_value "
        f"WHERE onboarding_case_uid = '{response.json()['onboarding_case_uid']}'",
    )
    assert count == 0, "the onboarding was made, its values were not recorded"


async def test_a_draft_action_is_not_run(client: httpx.AsyncClient, db: AsyncConnection) -> None:
    case = await started(client, "006-5004")
    await add_action(
        db, "portal.value.changed", 1, "record_values", '{"source": "customer"}', status="draft"
    )
    await post(
        client,
        event("portal.value.changed", {"onboarding_id": case}, values={"specialty": "retina"}),
    )
    assert await versions(db, case, "specialty") == [(1, "ophthalmology", True, "sales")]


async def test_the_actions_of_one_event_run_in_their_position_order(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    """With record_values moved before create_onboarding there is nothing to record into."""
    start = (
        "(SELECT uid FROM config.event_definition "
        "WHERE event_type = 'salesforce.opportunity.secure_voc')"
    )
    await db.exec_driver_sql(
        "UPDATE config.event_prerequisite_action SET position = position + 10 "
        f"WHERE event_definition_uid = {start}"
    )
    for action, position in (("record_values", 1), ("create_tenant", 2), ("create_onboarding", 3)):
        await db.exec_driver_sql(
            f"UPDATE config.event_prerequisite_action SET position = {position} "
            f"WHERE action_type = '{action}'"
        )
    response = await post(client, start_event("006-5005"))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "onboarding_not_found"


def factory_without_create_account() -> ActionFactory:
    """Every kind of action is written now, so tests that need one that is not build an app
    without create_account."""
    from app.runtime.actions import (
        AddExternalRef,
        CreateOnboarding,
        CreateTenant,
        CreateUser,
        RecordDecision,
        RecordDocument,
        RecordIdentifier,
        RecordValues,
    )

    return ActionFactory(
        [
            CreateTenant,
            CreateOnboarding,
            CreateUser,
            RecordValues,
            RecordDecision,
            RecordIdentifier,
            RecordDocument,
            AddExternalRef,
        ]
    )


async def test_an_action_that_is_configured_but_not_written_is_refused_not_skipped(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    await add_action(db, "portal.value.changed", 1, "create_account")
    case = await started(client, "006-5006")
    async with build_client(db, factory_without_create_account()) as bare:
        response = await post(bare, event("portal.value.changed", {"onboarding_id": case}))
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "action_not_implemented"


async def test_an_action_with_bad_parameters_is_refused_naming_nothing_of_the_event(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-5007")
    for params in ("{}", '{"source": "nobody"}', '{"source": "sales", "extra": 1}'):
        await db.exec_driver_sql(
            "DELETE FROM config.event_prerequisite_action WHERE position = 1 "
            "AND event_definition_uid = (SELECT uid FROM config.event_definition "
            "WHERE event_type = 'portal.value.changed')"
        )
        await add_action(db, "portal.value.changed", 1, "record_values", params)
        response = await post(
            client,
            event("portal.value.changed", {"onboarding_id": case}, values={"specialty": "x"}),
        )
        assert response.status_code == 500
        assert response.json()["error"]["code"] == "definition_invalid"


async def test_add_external_ref_takes_the_system_from_its_parameters(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-5008")
    await add_action(
        db, "salesforce.account.number_returned", 2, "add_external_ref", '{"system": "sap"}'
    )
    await post(client, event("salesforce.account.number_returned", {"opportunity_id": "006-5008"}))
    refs = (
        await db.exec_driver_sql(
            "SELECT system, external_id FROM runtime.external_ref "
            f"WHERE onboarding_case_uid = '{case}' ORDER BY system"
        )
    ).all()
    assert [tuple(r) for r in refs] == [("salesforce", "006-5008"), ("sap", "006-5008")]
    by_case = await post(
        client, event("salesforce.account.number_returned", {"onboarding_id": case})
    )
    assert by_case.status_code == 422 and by_case.json()["error"]["code"] == "subject_not_allowed"


# ------------------------------------------------------- the tenant, the user and the decision
def code_of(opportunity: str) -> str:
    return tenant_code_for(opportunity)


async def decisions(db: AsyncConnection, case: str) -> list[tuple[Any, ...]]:
    found = (
        await db.exec_driver_sql(
            "SELECT version_no, outcome, is_current, decided_by "
            "FROM runtime.onboarding_case_decision "
            f"WHERE onboarding_case_uid = '{case}' AND kind = 'contact_approval' "
            "ORDER BY version_no"
        )
    ).all()
    return [tuple(r) for r in found]


async def test_a_start_event_makes_a_tenant_of_its_own_and_every_row_carries_it(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = (await post(client, start_event("006-6001"))).json()
    tenant, case = body["tenant_uid"], body["onboarding_case_uid"]
    row = (
        await db.exec_driver_sql(
            "SELECT tenant_code, tenant_type, name, status FROM onboard.tenant "
            f"WHERE uid = '{tenant}'"
        )
    ).one()
    assert tuple(row) == (code_of("006-6001"), "external", "Patel Ophthalmology", "active")
    assert re.fullmatch(r"[A-Z][A-Z0-9_]{1,24}", row[0])
    for table, column in (
        ("onboarding_case", "uid"),
        ("onboarding_status_history", "onboarding_case_uid"),
        ("external_ref", "onboarding_case_uid"),
        ("onboarding_case_value", "onboarding_case_uid"),
        ("event_inbox", "onboarding_case_uid"),
    ):
        found = await db.exec_driver_sql(
            f"SELECT DISTINCT tenant_uid::text FROM runtime.{table} WHERE {column} = '{case}'"
        )
        assert [r[0] for r in found] == [tenant], table


async def test_each_onboarding_has_its_own_tenant(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    first = (await post(client, start_event("006-6002"))).json()
    second = (await post(client, start_event("006-6003"))).json()
    assert first["tenant_uid"] != second["tenant_uid"]
    assert code_of("006-6002") != code_of("006-6003")
    assert code_of("006-4411") != code_of("006_4411"), "punctuation alone does not make a clash"


async def test_the_contact_becomes_the_primary_user_of_the_tenant_not_yet_invited(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = (await post(client, start_event("006-6004"))).json()
    user = (
        await db.exec_driver_sql(
            "SELECT u.user_type, u.status, u.display_name, a.is_primary, a.okta_login, "
            'a.sync_state, a.okta_user_id FROM onboard."user" u '
            "JOIN onboard.user_addon_info a ON a.user_uid = u.uid "
            f"WHERE lower(u.email) = lower('{EMAIL}')"
        )
    ).one()
    assert tuple(user) == (
        "external",
        "pending_approval",
        "Amit Patel",
        True,
        EMAIL,
        "pending",
        None,
    ), "recorded, with no Okta account and no invitation"
    members = (
        await db.exec_driver_sql(
            "SELECT t.uid::text FROM onboard.user_tenant ut JOIN onboard.tenant t "
            'ON t.uid = ut.tenant_uid JOIN onboard."user" u ON u.uid = ut.user_uid '
            f"WHERE lower(u.email) = lower('{EMAIL}')"
        )
    ).all()
    assert [m[0] for m in members] == [body["tenant_uid"]]


async def test_a_contact_without_a_name_is_shown_by_the_start_of_the_address(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = start_event("006-6008", contact={"email": "front.desk@example.invalid"})
    assert (await post(client, body)).status_code == 202
    name = await one(
        db,
        'SELECT display_name FROM onboard."user" '
        "WHERE lower(email) = 'front.desk@example.invalid'",
    )
    assert name == "front.desk"


async def test_the_same_person_on_two_onboardings_is_one_user_in_two_tenants(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    first = (await post(client, start_event("006-6009"))).json()
    second = (await post(client, start_event("006-6010"))).json()
    users = f"SELECT count(*) FROM onboard.\"user\" WHERE lower(email) = lower('{EMAIL}')"
    assert await one(db, users) == 1
    tenants = (
        await db.exec_driver_sql(
            "SELECT ut.tenant_uid::text FROM onboard.user_tenant ut "
            'JOIN onboard."user" u ON u.uid = ut.user_uid '
            f"WHERE lower(u.email) = lower('{EMAIL}')"
        )
    ).all()
    assert {t[0] for t in tenants} == {first["tenant_uid"], second["tenant_uid"]}


async def test_the_same_opportunity_sent_again_makes_no_second_tenant_or_user(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    first = (await post(client, start_event("006-6011"))).json()
    second = (await post(client, start_event("006-6011"))).json()
    assert second["started"] is False and second["tenant_uid"] == first["tenant_uid"]
    code = code_of("006-6011")
    assert await one(db, f"SELECT count(*) FROM onboard.tenant WHERE tenant_code = '{code}'") == 1
    users = f"SELECT count(*) FROM onboard.\"user\" WHERE lower(email) = lower('{EMAIL}')"
    assert await one(db, users) == 1
    members = f"SELECT count(*) FROM onboard.user_tenant WHERE tenant_uid = '{first['tenant_uid']}'"
    assert await one(db, members) == 1


async def test_a_start_event_needs_a_tenant_and_a_contact_and_keeps_nothing_without(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    no_tenant = start_event("006-6005")
    del no_tenant["tenant"]
    refused = await post(client, no_tenant)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "tenant_required"
    no_contact = start_event("006-6006")
    del no_contact["contact"]
    refused = await post(client, no_contact)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "contact_required"
    for opportunity in ("006-6005", "006-6006"):
        sql = f"SELECT count(*) FROM onboard.tenant WHERE tenant_code = '{code_of(opportunity)}'"
        assert await one(db, sql) == 0, "the tenant made before the refusal was rolled back"
    assert await one(db, "SELECT count(*) FROM runtime.onboarding_case") == 0


async def test_create_onboarding_without_a_tenant_before_it_is_a_configuration_error(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    await db.exec_driver_sql(
        "DELETE FROM config.event_prerequisite_action WHERE action_type = 'create_tenant'"
    )
    response = await post(client, start_event("006-6012"))
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "definition_invalid"
    assert await one(db, "SELECT count(*) FROM runtime.onboarding_case") == 0


async def test_the_contact_decision_is_a_version_and_a_repeat_changes_nothing(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-6013")

    def decided(status: str) -> dict[str, Any]:
        return event(
            "command_center.contact.decided", {"onboarding_id": case}, status=status, actor="s.shah"
        )

    assert (await post(client, decided("approved"))).status_code == 202
    assert await decisions(db, case) == [(1, "approved", True, "s.shah")]
    await post(client, decided("approved"))
    assert await decisions(db, case) == [(1, "approved", True, "s.shah")], (
        "same outcome, no version"
    )
    await post(client, decided("rejected"))
    assert await decisions(db, case) == [
        (1, "approved", False, "s.shah"),
        (2, "rejected", True, "s.shah"),
    ]


async def test_a_decision_without_an_actor_is_recorded_as_from_its_source(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-6014")
    body = event("command_center.contact.decided", {"onboarding_id": case}, status="approved")
    await post(client, body)
    assert await decisions(db, case) == [(1, "approved", True, "command_center")]


async def test_a_decision_event_needs_a_status_the_definition_allows(
    client: httpx.AsyncClient,
) -> None:
    case = await started(client, "006-6015")
    for extra in ({}, {"status": "maybe"}):
        body = event("command_center.contact.decided", {"onboarding_id": case}, **extra)
        response = await post(client, body)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_status"


async def test_a_decision_for_an_onboarding_that_does_not_exist_is_refused(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = event(
        "command_center.contact.decided", {"onboarding_id": str(uuid.uuid4())}, status="approved"
    )
    response = await post(client, body)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "onboarding_not_found"
    assert await one(db, "SELECT count(*) FROM runtime.onboarding_case_decision") == 0


# ------------------------------------------------- a new kind of action: a class, one registration
async def test_a_new_kind_of_action_is_a_class_and_one_registration(db: AsyncConnection) -> None:
    """A kind of action with no class is refused. Register one in the factory the app is built with
    (here a stand-in for create_account, which the app has not been given), and the same row runs:
    nothing else is touched."""

    class StubParams(BaseModel):
        model_config = ConfigDict(extra="forbid")

        label: str

    class Stub(ActionExecutor):
        action_type = EventActionType.CREATE_ACCOUNT
        params_model = StubParams
        params: StubParams

        async def execute(self, ctx: Context) -> None:
            case = ctx.require_onboarding()
            await ctx.repo.add_external_ref(case, "stub", f"{self.params.label}-{case.uid}")

    factory = factory_without_create_account()
    factory.register(Stub)
    async with (
        build_client(db) as full,
        build_client(db, factory_without_create_account()) as plain,
        build_client(db, action_factory=factory) as custom,
    ):
        case = await started(full, "006-8001")  # the start event itself needs create_account
        await add_action(db, "portal.value.changed", 1, "create_account", '{"label": "site"}')
        body = event("portal.value.changed", {"onboarding_id": case})
        refused = await post(plain, body)
        assert refused.status_code == 500
        assert refused.json()["error"]["code"] == "action_not_implemented"
        accepted = await post(custom, event("portal.value.changed", {"onboarding_id": case}))
        assert accepted.status_code == 202
    ref = await one(
        db,
        f"SELECT external_id FROM runtime.external_ref WHERE system = 'stub' "
        f"AND onboarding_case_uid = '{case}'",
    )
    assert ref == f"site-{case}"


async def version_of(db: AsyncConnection, workflow_key: str) -> uuid.UUID:
    return uuid.UUID(
        str(
            await one(
                db,
                "SELECT c.workflow_version_uid FROM config.workflow_current_version c "
                "JOIN config.workflow w ON w.uid = c.workflow_uid "
                f"WHERE w.workflow_key = '{workflow_key}'",
            )
        )
    )


async def test_a_root_onboarding_is_never_given_the_child_workflow(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    response = await post(client, start_event("006-child-lookup-1"))
    assert response.status_code == 202, response.text
    used = await one(
        db,
        "SELECT workflow_version_uid FROM runtime.onboarding_case "
        "WHERE opportunity_id = '006-child-lookup-1'",
    )
    assert used == await version_of(db, "provider_solutions")
    assert used != await version_of(db, "provider_site")
    # Phase 1: a parent-only onboarding names no parent and no site (the Phase 2 columns stay null)
    assert (
        await one(
            db,
            "SELECT parent_onboarding_case_uid IS NULL AND site_account_uid IS NULL "
            "FROM runtime.onboarding_case WHERE opportunity_id = '006-child-lookup-1'",
        )
        is True
    )


async def test_the_lookup_gives_a_child_the_child_workflow_and_a_root_the_parent_one(
    db: AsyncConnection,
) -> None:
    from app.repository.intake import IntakeRepository

    parent_version = await version_of(db, "provider_solutions")
    child_version = await version_of(db, "provider_site")
    types = await db.exec_driver_sql("SELECT uid FROM config.customer_type")
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        repo = IntakeRepository(session)
        for (customer_type,) in types:
            assert await repo.current_version_uid(customer_type) == parent_version
            assert await repo.current_version_uid(customer_type, for_child=True) == child_version
