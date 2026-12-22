"""The listener without a database: the input format, coercion, settings, the token and the body."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.main import create_app
from app.repository.intake import coerce
from app.schemas import Contact, EventIn, Subject, TenantIn
from app.tenant_code import tenant_code_for
from testing.support import SERVICES


@pytest.fixture(autouse=True)
def _user_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_settings() needs the user-service address and the runner's key."""
    monkeypatch.setenv("USER_SERVICE_URL", "http://user-service:8003/")
    monkeypatch.setenv("USER_SERVICE_TOKEN", "u" * 24)
    monkeypatch.setenv("CONFIGURATOR_SERVICE_URL", "http://configurator-service:8010/")
    monkeypatch.setenv("CONFIGURATOR_SERVICE_TOKEN", "c" * 24)


TOKEN = "t" * 24
TOKENS = '{"event-source": "' + TOKEN + '"}'
CASE = str(uuid.uuid4())


def envelope(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "event_type": "portal.customer.signed_in",
        "dedupe_key": "k1",
        "subject": {"onboarding_id": CASE},
    }
    body.update(overrides)
    return body


# ---------------------------------------------------------------- the input format
def test_the_smallest_event_has_a_type_a_key_and_a_subject() -> None:
    event = EventIn.model_validate(envelope())
    assert event.values == {} and event.data == {} and event.status is None
    assert event.subject.kind == "onboarding" and event.subject.ident == CASE


def test_a_full_start_event_is_accepted() -> None:
    event = EventIn.model_validate(
        envelope(
            event_type="salesforce.opportunity.secure_voc",
            occurred_at="2026-11-28T09:30:00Z",
            subject={"opportunity_id": "006-4411"},
            customer_type="independent_pharmacy",
            tenant={"name": "Patel Ophthalmology"},
            contact={"email": "dr.patel@example.invalid", "first_name": "Amit"},
            actor="s.shah",
            values={"specialty": "ophthalmology", "location_count": 3},
            data={"anything": {"the": "source sent"}},
        )
    )
    assert event.subject.kind == "opportunity" and event.subject.system == "opportunity"
    assert event.occurred_at is not None and event.occurred_at.year == 2026
    assert event.tenant == TenantIn(name="Patel Ophthalmology")
    assert event.contact == Contact(email="dr.patel@example.invalid", first_name="Amit")
    assert event.actor == "s.shah"


def test_a_subject_names_exactly_one_onboarding() -> None:
    assert Subject(opportunity_id="006-1").ident == "006-1"
    ref = Subject.model_validate({"external_ref": {"system": "docusign", "id": "env-1"}})
    assert (ref.kind, ref.system, ref.ident) == ("external_ref", "docusign", "env-1")
    for bad in (
        {},
        {"opportunity_id": "006-1", "onboarding_id": CASE},
        {"onboarding_id": CASE, "external_ref": {"system": "docusign", "id": "e"}},
    ):
        with pytest.raises(ValidationError):
            Subject.model_validate(bad)


@pytest.mark.parametrize(
    "bad",
    [
        envelope(event_type="Not A Type"),
        envelope(event_type="nodots"),
        envelope(dedupe_key=""),
        envelope(subject={}),
        envelope(subject={"onboarding_id": "not-a-uuid"}),
        envelope(subject={"external_ref": {"system": "Dock Usign", "id": "e"}}),
        envelope(status="Not A Status"),
        envelope(customer_type="Space Agency"),
        envelope(values={"Bad Key": 1}),
        envelope(values=[1]),
        envelope(tenant={}),
        envelope(tenant={"name": ""}),
        envelope(tenant={"name": "x", "extra": 1}),
        envelope(contact={}),
        envelope(contact={"email": "not an address"}),
        envelope(contact={"email": "a@b.invalid", "phone": "1"}),
        envelope(actor=""),
        envelope(occurred_at="yesterday"),
        envelope(extra=1),
        {"event_type": "portal.customer.signed_in", "subject": {"onboarding_id": CASE}},
    ],
)
def test_a_malformed_envelope_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        EventIn.model_validate(bad)


# ---------------------------------------------------------------- values of a start event
def test_a_value_is_stored_in_the_column_of_its_type() -> None:
    assert coerce("text", "x") == ("value_text", "x")
    assert coerce("code", "x") == ("value_text", "x")
    assert coerce("identifier", 42) == ("value_text", "42")
    assert coerce("numeric", 1250000) == ("value_numeric", Decimal("1250000"))
    assert coerce("numeric", 1.5) == ("value_numeric", Decimal("1.5"))
    assert coerce("boolean", False) == ("value_boolean", False)
    assert coerce("json", ["technology"]) == ("value_json", '["technology"]')
    column, value = coerce("date", "2026-11-28") or ("", None)
    assert column == "value_date" and str(value) == "2026-11-28"


@pytest.mark.parametrize(
    ("data_type", "value"),
    [
        ("numeric", "12"),  # a number sent as text is not guessed at
        ("numeric", True),
        ("boolean", 1),
        ("boolean", "true"),
        ("text", True),
        ("text", ["a"]),
        ("date", "28/11/2026"),
        ("date", 20261128),
        ("text", None),
        ("unknown_type", "x"),
    ],
)
def test_a_value_that_does_not_fit_its_type_is_not_accepted(data_type: str, value: object) -> None:
    assert coerce(data_type, value) is None


# ---------------------------------------------------------------- settings
SERVICE_ENV = {
    "CASE_SERVICE_URL": "http://case-service:8006",
    "CASE_SERVICE_TOKEN": "c" * 24,
    "USER_SERVICE_URL": "http://user-service:8003",
    "USER_SERVICE_TOKEN": "u" * 24,
}


@pytest.fixture(autouse=True)
def _service_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The runner needs the two services it calls to start."""
    for name, value in SERVICE_ENV.items():
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize("name", sorted(SERVICE_ENV))
def test_the_runner_refuses_to_start_without_the_services_it_calls(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", TOKENS)
    monkeypatch.delenv(name)
    with pytest.raises(RuntimeError, match=name):
        get_settings()


@pytest.mark.parametrize("environment", [None, "", "prod", "production", "uat", "stage", "qa2"])
def test_the_runner_is_refused_unless_the_environment_is_local_dev_or_qa(
    monkeypatch: pytest.MonkeyPatch, environment: str | None
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", TOKENS)
    monkeypatch.setenv("WORKER_CONSOLE_API", "true")
    if environment is None:
        monkeypatch.delenv("ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("ENVIRONMENT", environment)
    with pytest.raises(RuntimeError, match="ENVIRONMENT=local"):
        get_settings()


def test_the_old_switch_name_is_noticed_not_silently_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", TOKENS)
    monkeypatch.setenv("ENVIRONMENT", "local")
    # the OLD name is set on purpose: the point of the test is that it is refused, not ignored
    monkeypatch.setenv("WORKER_TEST_UI", "true")
    with pytest.raises(RuntimeError, match="WORKER_CONSOLE_API"):
        get_settings()


@pytest.mark.parametrize("environment", ["local", "dev", "qa", " DEV "])
def test_the_runner_starts_in_local_dev_and_qa_and_is_off_otherwise(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", TOKENS)
    monkeypatch.setenv("WORKER_CONSOLE_API", "true")
    monkeypatch.setenv("ENVIRONMENT", environment)
    assert get_settings().console_api_enabled is True
    monkeypatch.delenv("WORKER_CONSOLE_API")
    monkeypatch.delenv("ENVIRONMENT")
    assert get_settings().console_api_enabled is False


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("", "WORKFLOW_RUNNER_TOKENS is required"),
        ("not json", "WORKFLOW_RUNNER_TOKENS is required"),
        ('{"salesforce": "' + "k" * 24 + '"}', "unknown caller"),
        ('{"bff-internal": "short"}', "at least 24"),
        ('{"bff-internal": "' + "k" * 24 + '", "event-source": "' + "k" * 24 + '"}', "same key"),
    ],
)
def test_the_service_keys_are_one_per_known_caller_and_long_enough(
    monkeypatch: pytest.MonkeyPatch, raw: str, message: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", raw)
    with pytest.raises(RuntimeError, match=message):
        get_settings()


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("USER_SERVICE_URL", "", "USER_SERVICE_URL is required"),
        ("USER_SERVICE_TOKEN", "", "USER_SERVICE_TOKEN is required"),
        ("USER_SERVICE_TOKEN", "short", "at least 24"),
    ],
)
def test_the_user_service_address_and_key_are_required(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, message: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", TOKENS)
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match=message):
        get_settings()


def test_the_user_service_settings_are_read_and_the_key_is_not_in_the_repr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", TOKENS)
    settings = get_settings()
    assert settings.user_service_url == "http://user-service:8003"  # no trailing slash
    assert settings.user_service_token == "u" * 24
    assert "u" * 24 not in repr(settings)


def test_the_old_single_key_is_no_longer_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.delenv("WORKFLOW_RUNNER_TOKENS", raising=False)
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", TOKEN)
    with pytest.raises(RuntimeError, match="no longer read"):
        get_settings()


def test_settings_need_a_database_and_a_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", TOKENS)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        get_settings()
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", '{"bff-internal": "short"}')
    with pytest.raises(RuntimeError, match="WORKFLOW_RUNNER_TOKENS"):
        get_settings()
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", TOKENS)
    monkeypatch.setenv("DB_POOL_SIZE", "x")
    with pytest.raises(RuntimeError, match="DB_POOL_SIZE"):
        get_settings()
    monkeypatch.setenv("DB_POOL_SIZE", "3")
    settings = get_settings()
    assert (settings.pool_size, dict(settings.service_tokens)) == (3, {"event-source": TOKEN})


# ---------------------------------------------------------------- the HTTP surface, no database
@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app(
        Settings(
            database_url="postgresql://x@localhost:1/none",
            service_tokens={"event-source": TOKEN},
            **SERVICES,
        )
    )
    with TestClient(app) as test_client:  # runs the lifespan: the engine is built, not connected
        yield test_client


def test_events_need_the_service_token(client: TestClient) -> None:
    missing = client.post("/events", json=envelope())
    wrong = client.post("/events", json=envelope(), headers={"X-Service-Token": "w" * 24})
    for response in (missing, wrong):
        assert response.status_code == 401
        error = response.json()["error"]
        assert error["code"] == "unauthorized"
        assert error["reference"] == response.headers["x-request-id"]


def test_health_needs_no_token(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}


def test_a_malformed_envelope_is_a_422_that_names_fields_not_values(client: TestClient) -> None:
    response = client.post(
        "/events",
        json=envelope(event_type="Not A Type", subject={}),
        headers={"X-Service-Token": TOKEN},
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert "event_type" in error["message"] and "Not A Type" not in error["message"]
    assert error["reference"] == response.headers["x-request-id"]


def message_for(client: TestClient, body: dict[str, Any]) -> str:
    response = client.post("/events", json=body, headers={"X-Service-Token": TOKEN})
    assert response.status_code == 422
    return str(response.json()["error"]["message"])


def test_a_422_names_the_rule_that_was_broken_never_the_value(client: TestClient) -> None:
    message = message_for(client, envelope(event_type="Not-A-Type"))
    assert "event_type" in message and "must match ^[a-z0-9_]+" in message
    assert "Not-A-Type" not in message, "the value that was sent is not echoed"


def test_a_422_for_a_missing_extra_or_too_long_field_says_so(client: TestClient) -> None:
    missing = message_for(client, {"event_type": "a.b", "subject": {"onboarding_id": CASE}})
    assert "dedupe_key (is required)" in missing
    extra = message_for(client, envelope(surprise="do-not-echo-me"))
    assert "surprise (is not allowed)" in extra and "do-not-echo-me" not in extra
    long = message_for(client, envelope(tenant={"name": "x" * 201}))
    assert "tenant.name (at most 200 characters)" in long
    short = message_for(client, envelope(tenant={"name": ""}))
    assert "tenant.name (at least 1 characters)" in short


def test_a_422_from_our_own_validators_says_what_they_say(client: TestClient) -> None:
    assert "give exactly one of opportunity_id, onboarding_id, external_ref" in message_for(
        client, envelope(subject={})
    )
    assert "identifiers must be of a known type: duns" in message_for(
        client, envelope(identifiers={"duns": "123456789"})
    )


def test_an_event_over_the_limit_is_refused() -> None:
    settings = Settings(
        database_url="postgresql://x@localhost:1/none",
        service_tokens={"event-source": TOKEN},
        max_payload_bytes=50,
        **SERVICES,
    )
    with TestClient(create_app(settings)) as test_client:
        response = test_client.post(
            "/events",
            json=envelope(data={"blob": "x" * 200}),
            headers={"X-Service-Token": TOKEN},
        )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_the_input_format_is_published_in_the_openapi_document() -> None:
    settings = Settings(
        database_url="postgresql://x@localhost:1/none",
        service_tokens={"event-source": TOKEN},
        enable_docs=True,
        **SERVICES,
    )
    client = TestClient(create_app(settings))
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    assert {"EventIn", "Subject", "ExternalRef", "EventAccepted"} <= set(schemas)
    assert set(schemas["EventIn"]["properties"]) == {
        "event_type",
        "dedupe_key",
        "occurred_at",
        "subject",
        "status",
        "customer_type",
        "tenant",
        "contact",
        "actor",
        "reason",
        "values",
        "identifiers",
        "account",
        "accounts",
        "data",
    }
    assert set(schemas["EventIn"]["required"]) == {"event_type", "dedupe_key", "subject"}


# ---------------------------------------------------------------- the code of a customer tenant
VALID_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,24}$")


@pytest.mark.parametrize(
    "opportunity",
    [
        "006-4411",
        "006_4411",
        "x",
        "!!!",
        "a" * 200,
        "  spaced out  ",
        "ünïcode-ID",
        "006-4411-" * 20,
    ],
)
def test_a_tenant_code_always_fits_what_the_database_accepts(opportunity: str) -> None:
    assert VALID_CODE.fullmatch(tenant_code_for(opportunity))


def test_the_same_opportunity_gives_the_same_code_and_two_opportunities_two_codes() -> None:
    assert tenant_code_for("006-4411") == tenant_code_for("006-4411")
    assert tenant_code_for("006-4411") != tenant_code_for("006-4412")
    assert tenant_code_for("006-4411") != tenant_code_for("006_4411"), "punctuation is not a clash"
    assert tenant_code_for("a" * 200) != tenant_code_for("a" * 201)


def test_a_tenant_code_starts_with_the_readable_part_of_the_opportunity() -> None:
    assert tenant_code_for("006-4411").startswith("OPP_006_4411_")
    assert len(tenant_code_for("006-4411-" * 20)) == 25
