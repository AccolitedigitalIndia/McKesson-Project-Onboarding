"""Staff or customer: what the database says first, the staff-domain list only when it cannot say."""

from __future__ import annotations

import pytest
from app.data import onboard_users
from app.signin.audience import is_staff_signin
from app.signin.config import SigninConfig

STAFF_DOMAIN = "mckesson.example"


def _config(staff_signin_url: str = "http://localhost:5174/auth/login") -> SigninConfig:
    return SigninConfig(
        staff_email_domains=frozenset({STAFF_DOMAIN}), staff_signin_url=staff_signin_url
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
