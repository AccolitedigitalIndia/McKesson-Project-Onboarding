"""The contact email check (contact_email.check): a valid business email that is not a duplicate."""

from __future__ import annotations

import dataclasses
import uuid

import pytest

from app.adapters.base import AdapterContext, AdapterError
from app.adapters.contact_email import ContactEmailCheck, PinnedRule
from app.adapters.factory import default_adapters
from app.clients import ServiceClients, ServiceUnavailable
from app.errors import ApiError
from app.executor.base import PermanentFailure

CTX = AdapterContext(uuid.uuid4(), "TENANT", uuid.uuid4())


class FakeUsers:
    """Stands in for user-service: how many other users hold the address."""

    def __init__(self, others: int = 0, error: Exception | None = None) -> None:
        self.others = others
        self.error = error
        self.asked: list[tuple[str, uuid.UUID]] = []

    async def other_holders_of_email(self, email: str, tenant_uid: uuid.UUID) -> int:
        self.asked.append((email, tenant_uid))
        if self.error is not None:
            raise self.error
        return self.others


class FakeRules:
    """Stands in for the pinned rule: the version the case's workflow version pins."""

    def __init__(self, rule: PinnedRule | None) -> None:
        self.rule = rule

    async def pinned(self, session: object, case_uid: uuid.UUID) -> PinnedRule | None:
        return self.rule


FREE = frozenset({"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com"})

DEFAULT_RULE = PinnedRule(1, FREE)


def check(
    users: FakeUsers,
    email: str,
    *,
    rule: PinnedRule | None = DEFAULT_RULE,
) -> ContactEmailCheck:
    clients = dataclasses.replace(ServiceClients.unconnected(), users=users)  # type: ignore[arg-type]
    factory = default_adapters("off", clients, contact_email_rules=FakeRules(rule))  # type: ignore[arg-type]
    return factory.create("contact_email.check", {"email": email})  # type: ignore[return-value]


async def test_a_business_address_nobody_else_holds_is_valid() -> None:
    users = FakeUsers(others=0)
    result = await check(users, "amit@patel-ophthalmology.com").call(CTX)
    assert result.outcome == "valid"
    assert result.data == {"status": "valid"}  # exactly this: the workflow compares it as a whole
    assert users.asked == [("amit@patel-ophthalmology.com", CTX.tenant_uid)]


@pytest.mark.parametrize("email", ["not-an-email", "a@b", "a@@b.com", "@b.com", "a b@c.com", ""])
async def test_a_malformed_address_is_invalid_and_no_service_is_asked(email: str) -> None:
    users = FakeUsers()
    result = await check(users, email).call(CTX)
    assert (result.outcome, result.data["status"]) == ("invalid", "invalid")
    assert result.data["reason"] == "The address is not a valid email address"
    assert users.asked == []


@pytest.mark.parametrize("email", ["jane@gmail.com", "Jane@GMAIL.com", "  j@Yahoo.com  "])
async def test_a_free_provider_is_refused_in_any_case_and_no_service_is_asked(email: str) -> None:
    users = FakeUsers()
    result = await check(users, email).call(CTX)
    assert result.outcome == "free_domain" and result.data["status"] == "free_domain"
    assert "free email provider" in result.data["reason"]
    assert users.asked == []


async def test_an_address_another_user_holds_is_a_duplicate() -> None:
    result = await check(FakeUsers(others=1), "amit@patel-ophthalmology.com").call(CTX)
    assert result.outcome == "duplicate" and result.data["status"] == "duplicate"
    assert "already" in result.data["reason"]


async def test_the_answer_names_no_address() -> None:
    result = await check(FakeUsers(others=1), "amit@patel-ophthalmology.com").call(CTX)
    assert "patel" not in repr(result)  # the stored result and the inbox line carry no PII


async def test_a_service_outage_is_retried_by_the_executor() -> None:
    users = FakeUsers(error=ServiceUnavailable("user-service", "timeout"))
    with pytest.raises(AdapterError):
        await check(users, "amit@patel-ophthalmology.com").call(CTX)


async def test_a_refusal_of_the_service_is_final() -> None:
    users = FakeUsers(error=ApiError(403, "forbidden", "no"))
    with pytest.raises(PermanentFailure, match="forbidden"):
        await check(users, "amit@patel-ophthalmology.com").call(CTX)


def test_it_is_real_and_in_every_mode_and_raises_its_answer_as_an_event() -> None:
    for mode in ("off", "simulated", "manual"):
        factory = default_adapters(mode, ServiceClients.unconnected())
        assert "contact_email.check" in factory.operations
        assert factory.is_mock("contact_email.check") is False
    operation = default_adapters("off", ServiceClients.unconnected()).create(
        "contact_email.check", {"email": "a@b.com"}
    )
    assert operation.response_event == "adapters.contact_email.checked"
    assert operation.result_field == "contact_email_check"
    assert operation.timed is False and operation.human_task(CTX) is None


def test_it_needs_the_email() -> None:
    with pytest.raises(PermanentFailure, match="email"):
        default_adapters("off", ServiceClients.unconnected()).create("contact_email.check", {})


async def test_the_free_domains_are_the_pinned_rules_not_a_fixed_list() -> None:
    pinned = PinnedRule(1, frozenset({"corp-free.test"}))
    free = await check(FakeUsers(), "x@corp-free.test", rule=pinned).call(CTX)
    gmail = await check(FakeUsers(), "x@gmail.com", rule=pinned).call(CTX)
    assert free.outcome == "free_domain" and gmail.outcome == "valid"


async def test_a_stopped_release_names_the_pinned_rule_version() -> None:
    """AC7: the answer says which rule version gave it (the one the workflow version pins)."""
    pinned = PinnedRule(7, FREE)
    result = await check(FakeUsers(), "jane@gmail.com", rule=pinned).call(CTX)
    assert result.data["rule"] == "contact_email_v7"
    assert result.note == "rule contact_email v7: free_domain"


async def test_a_workflow_version_that_pins_no_rule_stops_for_good() -> None:
    with pytest.raises(PermanentFailure, match="contact_email"):
        await check(FakeUsers(), "a@b.com", rule=None).call(CTX)
