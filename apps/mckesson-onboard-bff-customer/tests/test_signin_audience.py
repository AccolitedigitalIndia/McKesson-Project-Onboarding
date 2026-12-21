"""Staff or customer: the database decides first; the domain list only when it cannot say."""

from __future__ import annotations

import pytest
from app.data import onboard_users
from app.signin.audience import (
    AUDIENCE_LOOKUP_FAILED,
    STAFF_IDENTITY,
    completion_refusal,
    is_staff_signin,
)
from app.signin.config import EnumerationMode, SigninConfig

STAFF_DOMAIN = "mckesson.example"


def _config(
    staff_signin_url: str = "http://localhost:5174/auth/login",
    mode: EnumerationMode = EnumerationMode.EXPLICIT,
) -> SigninConfig:
    return SigninConfig(
        staff_email_domains=frozenset({STAFF_DOMAIN}),
        staff_signin_url=staff_signin_url,
        enumeration_mode=mode,
    )


def _kind(monkeypatch: pytest.MonkeyPatch, answer: str | None) -> None:
    async def user_kind(email: str) -> str | None:
        return answer

    monkeypatch.setattr(onboard_users, "user_kind", user_kind)


async def test_a_staff_user_on_any_domain_is_staff(monkeypatch: pytest.MonkeyPatch) -> None:
    _kind(monkeypatch, "internal")
    assert await is_staff_signin(_config(), "contractor@other.example") is True


async def test_a_customer_on_a_staff_domain_is_not_staff(monkeypatch: pytest.MonkeyPatch) -> None:
    _kind(monkeypatch, "external")
    assert await is_staff_signin(_config(), f"partner@{STAFF_DOMAIN}") is False


async def test_when_the_database_has_no_answer_the_domain_decides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kind(monkeypatch, None)
    assert await is_staff_signin(_config(), f"someone@{STAFF_DOMAIN}") is True
    assert await is_staff_signin(_config(), "someone@clinic.example") is False


async def test_a_staff_user_has_nowhere_to_go_without_a_staff_sign_in_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kind(monkeypatch, "internal")
    assert await is_staff_signin(_config(staff_signin_url=""), f"a@{STAFF_DOMAIN}") is False


async def test_in_generic_mode_the_database_never_says_staff_for_an_unlisted_domain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Generic mode never reveals whether an account exists: a stranger must not learn that an
    # address on another domain is a staff member's.
    _kind(monkeypatch, "internal")
    config = _config(mode=EnumerationMode.GENERIC)
    assert await is_staff_signin(config, "contractor@other.example") is False
    assert await is_staff_signin(config, f"staff@{STAFF_DOMAIN}") is True


async def test_at_completion_generic_mode_still_refuses_a_staff_user_on_an_unlisted_domain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # After authentication there is nothing to hide: a staff member must never get a customer
    # session because their domain is not on STAFF_EMAIL_DOMAINS.
    _kind(monkeypatch, "internal")
    config = _config(mode=EnumerationMode.GENERIC)
    assert await is_staff_signin(config, "contractor@other.example", refuse_when_unknown=True)


async def test_at_completion_a_staff_user_is_refused_without_a_staff_sign_in_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kind(monkeypatch, "internal")
    config = _config(staff_signin_url="")
    assert await is_staff_signin(config, f"a@{STAFF_DOMAIN}", refuse_when_unknown=True)


async def test_at_completion_a_customer_is_not_refused_without_a_staff_sign_in_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kind(monkeypatch, "external")
    config = _config(staff_signin_url="")
    assert not await is_staff_signin(config, "partner@clinic.example", refuse_when_unknown=True)


async def test_a_database_that_cannot_answer_falls_back_to_the_domain_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kind(monkeypatch, "unknown")
    assert await is_staff_signin(_config(), f"someone@{STAFF_DOMAIN}") is True
    assert await is_staff_signin(_config(), "someone@clinic.example") is False


async def test_refuse_when_unknown_counts_an_unverifiable_address_as_staff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kind(monkeypatch, "unknown")
    assert await is_staff_signin(_config(), "someone@clinic.example", refuse_when_unknown=True)


async def test_refuse_when_unknown_does_not_change_a_known_customer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kind(monkeypatch, "external")
    assert not await is_staff_signin(_config(), "partner@clinic.example", refuse_when_unknown=True)


# --- completion_refusal: refused either way, but the reason says which ---------------------------


async def test_completion_names_a_failed_lookup_apart_from_a_staff_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kind(monkeypatch, "unknown")
    assert await completion_refusal(_config(), "someone@clinic.example") == AUDIENCE_LOOKUP_FAILED


async def test_completion_names_a_staff_user_as_a_staff_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kind(monkeypatch, "internal")
    config = _config(mode=EnumerationMode.GENERIC)
    assert await completion_refusal(config, "contractor@other.example") == STAFF_IDENTITY


async def test_completion_lets_a_customer_in(monkeypatch: pytest.MonkeyPatch) -> None:
    _kind(monkeypatch, "external")
    assert await completion_refusal(_config(), f"partner@{STAFF_DOMAIN}") is None


async def test_completion_with_no_row_falls_back_to_the_domain_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kind(monkeypatch, None)
    assert await completion_refusal(_config(), f"someone@{STAFF_DOMAIN}") == STAFF_IDENTITY
    assert await completion_refusal(_config(), "someone@clinic.example") is None


async def test_completion_asks_the_database_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def user_kind(email: str) -> str | None:
        calls.append(email)
        return "internal"

    monkeypatch.setattr(onboard_users, "user_kind", user_kind)
    await completion_refusal(_config(), "a@clinic.example")
    assert len(calls) == 1


async def test_completion_looks_up_as_an_authenticated_caller_and_start_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[bool] = []

    async def user_kind(email: str) -> str | None:
        seen.append(onboard_users._authenticated.get())
        return "external"

    monkeypatch.setattr(onboard_users, "user_kind", user_kind)

    await completion_refusal(_config(), "someone@clinic.example")
    await is_staff_signin(_config(), "someone@clinic.example")

    assert seen == [True, False]
