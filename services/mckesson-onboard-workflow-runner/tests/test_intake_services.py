"""The start event's tenant and case come from user-service and case-service: what happens when
they answer, refuse, or do not answer."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.clients import ServiceUnavailable
from app.clients.case_service import CaseRef
from app.clients.user_service import TenantResult
from app.errors import ApiError
from app.runtime.actions.base import Context
from app.runtime.actions.onboarding import CreateOnboarding
from app.runtime.actions.tenant import CreateTenant
from app.runtime.intake import accept_event
from app.schemas import EventIn

TENANT, CASE = uuid.uuid4(), uuid.uuid4()
DEFINITION = SimpleNamespace(
    uid=uuid.uuid4(),
    event_type="salesforce.opportunity.secure_voc",
    statuses=None,
    dedupe_rule=None,
)


def start(**overrides: Any) -> EventIn:
    body: dict[str, Any] = {
        "event_type": DEFINITION.event_type,
        "dedupe_key": "k",
        "subject": {"opportunity_id": "006-1"},
        "customer_type": "independent_pharmacy",
        "tenant": {"name": "Patel", "salesforce_account_id": "001-1"},
        "contact": {"email": "a@example.invalid"},
    }
    body.update(overrides)
    return EventIn.model_validate(body)


class FakeUsers:
    def __init__(self, fail: Exception | None = None) -> None:
        self.fail, self.asked = fail, []

    async def create_tenant(self, **kw: Any) -> TenantResult:
        self.asked.append(kw)
        if self.fail:
            raise self.fail
        return TenantResult(TENANT, True)


class FakeCase:
    def __init__(self, fail: Exception | None = None) -> None:
        self.fail, self.asked = fail, []

    async def create_case(self, **kw: Any) -> CaseRef:
        self.asked.append(kw)
        if self.fail:
            raise self.fail
        return CaseRef(CASE, TENANT, created=True)


def ctx(users: FakeUsers, case: FakeCase, event: EventIn) -> Context:
    clients = SimpleNamespace(users=users, case=case)
    return Context(repo=None, event=event, definition=DEFINITION, clients=clients)  # type: ignore[arg-type]


async def test_create_tenant_asks_user_service_with_the_code_name_and_account() -> None:
    users = FakeUsers()
    c = ctx(users, FakeCase(), start())
    await CreateTenant(CreateTenant.params_model()).execute(c)
    assert (c.tenant_uid, c.tenant_created) == (TENANT, True)
    asked = users.asked[0]
    assert asked["name"] == "Patel" and asked["salesforce_account_id"] == "001-1"
    assert asked["tenant_code"].startswith("OPP")


async def test_a_refusal_of_user_service_is_the_senders_refusal() -> None:
    users = FakeUsers(ApiError(409, "tenant_code_taken", "taken"))
    with pytest.raises(ApiError) as caught:
        await CreateTenant(CreateTenant.params_model()).execute(ctx(users, FakeCase(), start()))
    assert (caught.value.status_code, caught.value.code) == (409, "tenant_code_taken")


async def test_create_onboarding_asks_case_service_and_takes_its_case() -> None:
    case = FakeCase()
    c = ctx(FakeUsers(), case, start())
    c.tenant_uid = TENANT
    await CreateOnboarding(CreateOnboarding.params_model()).execute(c)
    assert (c.case_uid, c.tenant_uid, c.created) == (CASE, TENANT, True)
    assert case.asked == [
        {
            "tenant_uid": TENANT,
            "opportunity_id": "006-1",
            "customer_type": "independent_pharmacy",
        }
    ]


@pytest.mark.parametrize("code", ["unknown_customer_type", "no_workflow"])
async def test_a_refusal_of_case_service_is_the_senders_refusal(code: str) -> None:
    case = FakeCase(ApiError(409 if code == "no_workflow" else 422, code, "x"))
    c = ctx(FakeUsers(), case, start())
    c.tenant_uid = TENANT
    with pytest.raises(ApiError) as caught:
        await CreateOnboarding(CreateOnboarding.params_model()).execute(c)
    assert caught.value.code == code


async def test_a_start_event_with_no_customer_type_is_a_422_before_any_call() -> None:
    case = FakeCase()
    c = ctx(FakeUsers(), case, start(customer_type=None))
    c.tenant_uid = TENANT
    with pytest.raises(ApiError) as caught:
        await CreateOnboarding(CreateOnboarding.params_model()).execute(c)
    assert caught.value.code == "customer_type_required" and case.asked == []


class IntakeRepo:
    session = SimpleNamespace()

    async def definition(self, event_type: str) -> Any:
        return DEFINITION

    async def insert_inbox(self, *a: Any) -> uuid.UUID:
        return uuid.uuid4()

    async def prerequisite_actions(self, uid: Any) -> list[Any]:
        return [SimpleNamespace(position=1, action_type="create_tenant", params={})]

    async def case_by_opportunity(self, opportunity_id: str) -> None:
        return None


async def test_an_outage_at_intake_is_a_503_and_nothing_is_kept() -> None:
    from app.runtime.actions import default_factory

    clients = SimpleNamespace(
        users=FakeUsers(ServiceUnavailable("user-service", "status 503")), case=FakeCase()
    )
    factory = default_factory(clients)  # type: ignore[arg-type]
    with pytest.raises(ApiError) as caught:
        await accept_event(IntakeRepo(), start(), factory, caller_kind="system")  # type: ignore[arg-type]
    assert (caught.value.status_code, caught.value.code) == (503, "service_unavailable")
