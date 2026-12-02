"""Which customer a signed-in person belongs to: `onboard.user` first, the older link table after.

The database query itself is covered against real PostgreSQL in
tests/integration/test_customer_link_from_onboard.py; here the lookups are scripted.
"""

from __future__ import annotations

import pytest
from app import access
from app.auth import AuthContext
from app.data import customer_repo, onboard_users
from app.data.customer_repo import CustomerLink

PATEL = "cust-patel-ophthalmology"


class Lookups:
    """Records every lookup so a test can assert what was (not) asked, and in which order."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.onboard_by_idp: CustomerLink | None = None
        self.onboard_by_email: CustomerLink | None = None
        self.old_by_sub: CustomerLink | None = None
        self.old_claim: CustomerLink | None = None

    async def find_customer_link(
        self, *, idp_user_id: str = "", email: str = ""
    ) -> CustomerLink | None:
        self.calls.append("onboard:idp" if idp_user_id else "onboard:email")
        return self.onboard_by_idp if idp_user_id else self.onboard_by_email

    async def get_link_for_sub(self, sub: str) -> CustomerLink | None:
        self.calls.append("old:sub")
        return self.old_by_sub

    async def claim_invite(self, sub: str, email: str) -> CustomerLink | None:
        self.calls.append("old:claim")
        return self.old_claim


@pytest.fixture
def lookups(monkeypatch: pytest.MonkeyPatch) -> Lookups:
    fake = Lookups()
    monkeypatch.setattr(onboard_users, "find_customer_link", fake.find_customer_link)
    monkeypatch.setattr(customer_repo, "get_link_for_sub", fake.get_link_for_sub)
    monkeypatch.setattr(customer_repo, "claim_invite", fake.claim_invite)
    return fake


def _user(email: str = "dr@clinic.test") -> AuthContext:
    return AuthContext(
        user_id="dr@clinic.test", org_id="", email=email, groups=[], idp_user_id="00u1"
    )


async def test_the_onboard_user_decides_and_the_older_table_is_not_asked(
    lookups: Lookups,
) -> None:
    lookups.onboard_by_idp = CustomerLink(PATEL, "Patel Retina Specialists, LLC", "member")

    link = await access.resolve_link(_user())

    assert link is not None and link.customer_code == PATEL
    assert lookups.calls == ["onboard:idp"]


async def test_a_first_login_is_found_by_email_before_the_older_invite_is_tried(
    lookups: Lookups,
) -> None:
    lookups.onboard_by_email = CustomerLink(PATEL, "Patel Retina Specialists, LLC", "member")

    link = await access.resolve_link(_user())

    assert link is not None and link.customer_code == PATEL
    assert lookups.calls == ["onboard:idp", "old:sub", "onboard:email"]


async def test_the_older_link_table_still_answers_when_onboard_has_no_customer(
    lookups: Lookups,
) -> None:
    lookups.old_by_sub = CustomerLink(PATEL, "Patel", "owner")

    link = await access.resolve_link(_user())

    assert link is not None and link.role == "owner"
    assert lookups.calls == ["onboard:idp", "old:sub"]


async def test_an_older_invite_is_claimed_only_after_onboard_found_nothing(
    lookups: Lookups,
) -> None:
    lookups.old_claim = CustomerLink(PATEL, "Patel", "owner")

    link = await access.resolve_link(_user())

    assert link is not None
    assert lookups.calls == ["onboard:idp", "old:sub", "onboard:email", "old:claim"]


async def test_nobody_is_linked_when_nothing_matches(lookups: Lookups) -> None:
    assert await access.resolve_link(_user()) is None
    assert lookups.calls == ["onboard:idp", "old:sub", "onboard:email", "old:claim"]


async def test_no_database_means_no_onboard_link(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(onboard_users, "is_db_enabled", lambda: False)

    assert await onboard_users.find_customer_link(idp_user_id="00u1", email="a@b.test") is None


async def test_a_database_error_is_swallowed_and_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken:
        def __call__(self) -> Broken:
            return self

        async def __aenter__(self) -> Broken:
            raise RuntimeError("boom")

        async def __aexit__(self, *exc: object) -> None:
            return None

    monkeypatch.setattr(onboard_users, "is_db_enabled", lambda: True)
    monkeypatch.setattr(onboard_users, "get_sessionmaker", lambda: Broken())
    monkeypatch.setenv("OKTA_ISSUER", "https://idp.test/oauth2/default")
    monkeypatch.delenv("OIDC_ISSUER", raising=False)

    assert await onboard_users.find_customer_link(idp_user_id="00u1") is None


def test_the_issuer_falls_back_to_okta_issuer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    monkeypatch.setenv("OKTA_ISSUER", " https://idp.test/oauth2/default ")
    assert onboard_users.idp_issuer() == "https://idp.test/oauth2/default"
    monkeypatch.setenv("OIDC_ISSUER", "https://other.test")
    assert onboard_users.idp_issuer() == "https://other.test"
