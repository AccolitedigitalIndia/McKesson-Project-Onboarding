"""First-sign-in activation edges that need no database."""

from __future__ import annotations

import pytest
from app.data import onboard_users


async def test_without_a_database_nothing_happens() -> None:
    # DATABASE_URL is unset by the suite's autouse fixture.
    assert (
        await onboard_users.activate_invited_user(email="a@example.com", idp_user_id="00u1")
        is False
    )
    assert await onboard_users.is_already_linked("00u1") is False


async def test_a_database_error_never_breaks_sign_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:nothing@127.0.0.1:1/unreachable")
    monkeypatch.setenv("OIDC_ISSUER", "https://idp.example")
    assert (
        await onboard_users.activate_invited_user(email="a@example.com", idp_user_id="00u1")
        is False
    )
    assert await onboard_users.is_already_linked("00u1") is False


async def test_user_kind_without_a_database_is_none() -> None:
    assert await onboard_users.user_kind("a@example.com") is None


async def test_a_database_error_makes_user_kind_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:nothing@127.0.0.1:1/unreachable")
    monkeypatch.setenv("OIDC_ISSUER", "https://idp.example")
    assert await onboard_users.user_kind("a@example.com") is None
