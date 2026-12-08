"""The lost-passkey offer's own account check: stricter than the email-step lookup."""

from __future__ import annotations

import pytest
from app.data import onboard_users


def _lookup(monkeypatch: pytest.MonkeyPatch, *, db: bool, answer: bool | None) -> None:
    async def has_active_account(email: str) -> bool | None:
        return answer

    monkeypatch.setattr(onboard_users, "is_db_enabled", lambda: db)
    monkeypatch.setattr(onboard_users, "has_active_account", has_active_account)


async def test_an_active_account_may_be_offered_the_replacement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _lookup(monkeypatch, db=True, answer=True)

    assert await onboard_users.may_offer_passkey_replacement("a@example.com") is True


async def test_an_account_that_is_not_active_may_not(monkeypatch: pytest.MonkeyPatch) -> None:
    _lookup(monkeypatch, db=True, answer=False)

    assert await onboard_users.may_offer_passkey_replacement("a@example.com") is False


async def test_a_database_that_cannot_answer_means_no(monkeypatch: pytest.MonkeyPatch) -> None:
    # The email-step check lets this through; the offer deletes every passkey, so it must not.
    _lookup(monkeypatch, db=True, answer=None)

    assert await onboard_users.may_offer_passkey_replacement("a@example.com") is False


async def test_with_no_database_there_is_nothing_to_check(monkeypatch: pytest.MonkeyPatch) -> None:
    _lookup(monkeypatch, db=False, answer=None)

    assert await onboard_users.may_offer_passkey_replacement("a@example.com") is True
