"""The contact email check (contact_email.check): a well-formed address at a business domain."""

from __future__ import annotations

import uuid

import pytest

from app.adapters.base import AdapterContext
from app.adapters.contact_email import FREE_EMAIL_DOMAINS, check_email, is_well_formed
from app.adapters.factory import default_adapters
from app.clients import ServiceClients
from app.executor.base import PermanentFailure

CTX = AdapterContext(uuid.uuid4(), "TENANT", uuid.uuid4())


def check(email: str):  # type: ignore[no-untyped-def]
    factory = default_adapters("off", ServiceClients.unconnected())
    return factory.create("contact_email.check", {"email": email})


@pytest.mark.parametrize(
    "email",
    [
        "amit@patel-ophthalmology.com",
        "first.last@sub.example.co.uk",
        "a+tag@example.org",
        "o'brien@example.com",
        "x@a-b.example.com",
    ],
)
def test_plain_business_addresses_are_well_formed(email: str) -> None:
    assert is_well_formed(email) and check_email(email) == "valid"


@pytest.mark.parametrize(
    "email",
    [
        "",
        "not-an-email",
        "a@b",  # no dotted domain
        "a@@b.com",
        "@b.com",
        "a@",
        "a b@c.com",
        "a\n@b.com",  # a line break is not a space, and $ would let one through
        "a@b\n.com",
        "a\t@b.com",
        "a@b.com.",  # no trailing dot
        "é@b.com",  # ASCII only
        "a@bücher.de",
        "a@b .com",
        "a..b@c.com",  # two dots in a row
        ".a@c.com",
        "a.@c.com",
        "a@-b.com",  # a label may not start or end with a hyphen
        "a@b-.com",
        "a@b..com",
        "a@b.c",  # a top-level domain is two letters or more
        "a@b.c0m",
        "a@[127.0.0.1]",
        "a" * 65 + "@b.com",  # local part over 64
        "a@" + "b" * 64 + ".com",  # label over 63
        "a@" + ("b" * 60 + ".") * 5 + "com",  # address over 254
    ],
)
def test_malformed_addresses_are_invalid(email: str) -> None:
    assert not is_well_formed(email) and check_email(email) == "invalid"


@pytest.mark.parametrize("email", ["jane@gmail.com", "Jane@GMAIL.com", "  j@Yahoo.com  "])
def test_a_free_provider_is_refused_in_any_case_and_with_spaces_around(email: str) -> None:
    assert check_email(email) == "free_domain"


def test_a_subdomain_of_a_free_provider_is_not_the_provider() -> None:
    assert check_email("a@mail.gmail.com") == "valid"
    assert "gmail.com" in FREE_EMAIL_DOMAINS


async def test_the_answer_of_a_valid_address_is_exactly_the_status() -> None:
    result = await check("amit@patel-ophthalmology.com").call(CTX)
    assert result.outcome == "valid"
    assert result.data == {"status": "valid"}  # exactly this: the workflow compares it as a whole


async def test_an_invalid_address_says_why() -> None:
    result = await check("not-an-email").call(CTX)
    assert (result.outcome, result.data["status"]) == ("invalid", "invalid")
    assert result.data["reason"] == "The address is not a valid email address"


async def test_a_free_provider_says_why() -> None:
    result = await check("jane@gmail.com").call(CTX)
    assert result.outcome == "free_domain" and result.data["status"] == "free_domain"
    assert "free email provider" in result.data["reason"]


async def test_an_empty_address_is_answered_invalid_not_refused() -> None:
    result = await check("").call(CTX)
    assert result.outcome == "invalid"


async def test_the_answer_and_the_log_name_no_address() -> None:
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        result = await check("amit@patel-ophthalmology.com").call(CTX)
    assert "patel" not in repr(result)  # the stored result and the inbox line carry no PII
    assert "patel" not in repr(logs)
    assert any(line["event"] == "contact_email_checked" for line in logs)


def test_it_is_real_and_in_every_mode_and_raises_its_answer_as_an_event() -> None:
    for mode in ("off", "simulated", "manual"):
        factory = default_adapters(mode, ServiceClients.unconnected())
        assert "contact_email.check" in factory.operations
        assert factory.is_mock("contact_email.check") is False
    operation = check("a@b.com")
    assert operation.response_event == "adapters.contact_email.checked"
    assert operation.result_field == "contact_email_check"
    assert operation.timed is False and operation.human_task(CTX) is None


def test_it_needs_the_email() -> None:
    with pytest.raises(PermanentFailure, match="email"):
        default_adapters("off", ServiceClients.unconnected()).create("contact_email.check", {})


async def test_an_oversized_address_is_refused_not_answered() -> None:
    with pytest.raises(PermanentFailure, match="email"):
        check("a" * 321)
