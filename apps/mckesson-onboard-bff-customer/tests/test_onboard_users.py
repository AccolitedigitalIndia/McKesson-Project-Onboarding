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


async def test_a_database_error_makes_user_kind_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:nothing@127.0.0.1:1/unreachable")
    monkeypatch.setenv("OIDC_ISSUER", "https://idp.example")
    assert await onboard_users.user_kind("a@example.com") == "unknown"


async def test_a_database_that_does_not_answer_in_time_makes_user_kind_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    class Hung:
        async def __aenter__(self) -> Hung:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

        async def execute(self, *args: object, **kwargs: object) -> object:
            await asyncio.sleep(30)  # the database never answers
            return []

    monkeypatch.setattr(onboard_users, "is_db_enabled", lambda: True)
    monkeypatch.setattr(onboard_users, "get_sessionmaker", lambda: lambda: Hung())
    monkeypatch.setattr(onboard_users, "KIND_LOOKUP_TIMEOUT_SECONDS", 0.05)

    assert await onboard_users.user_kind("a@example.com") == "unknown"
