"""The event listener against a database that has the Provider Solutions workflow, published.

The events are in the canonical input format (app.schemas.EventIn). The seed scripts and the
publish script run once, inside a transaction that is never committed; each test then works inside
a savepoint that is rolled back. So the database is left as it was, and a test sees the published
version without the draft being published for the others.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest_asyncio
import structlog
from mckesson_db import normalize_url
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, create_async_engine

from app.config import Settings
from app.db import get_session
from app.main import create_app
from tests.sql_files import SCRIPTS_DIR, scripts, statements

SYSTEM_USER = "ffffffff-ffff-ffff-ffff-ffffffffffff"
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


def build_client(db: AsyncConnection, **settings: Any) -> httpx.AsyncClient:
    app = create_app(Settings(database_url="postgresql://unused@localhost/none", **settings))

    async def session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as s:
            try:
                yield s
            except BaseException:
                await s.rollback()
                raise

    app.dependency_overrides[get_session] = session
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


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
        "INSERT INTO runtime.external_ref (created_by, updated_by, onboarding_case_uid, system, "
        f"external_id) VALUES ('{SYSTEM_USER}', '{SYSTEM_USER}', '{case}', 'docusign', 'env-8812')"
    )
    ref = {"external_ref": {"system": "docusign", "id": "env-8812"}}
    found = await post(client, event("docusign.envelope.completed", ref))
    assert found.json()["onboarding_case_uid"] == case
    other = {"external_ref": {"system": "hibcc", "id": "env-8812"}}
    elsewhere = await post(client, event("hibcc.hin.issued", other))
    assert elsewhere.json()["onboarding_case_uid"] is None, "the ref belongs to the docusign system"


async def test_an_event_for_an_onboarding_not_known_yet_is_stored_for_the_consumer(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    unknown_case = str(uuid.uuid4())
    for subject in ({"opportunity_id": "006-0000"}, {"onboarding_id": unknown_case}):
        response = await post(client, event("salesforce.account.number_returned", subject))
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
    credit = "command_center.credit.decided"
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
