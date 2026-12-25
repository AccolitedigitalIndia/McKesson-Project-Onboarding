"""A broker lookup must cost the same whether the identifier is unknown or another customer's.

``_visible_to`` used to return at once for an unknown identifier but read the database (and maybe
call Okta) for another customer's, so a signed-in customer who timed ``/brokers/dea/{n}`` could tell
which identifiers belong to McKesson customers. Both paths now read the caller's own customer once,
first. (MPL-351 review.)
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from app import access
from app.access import CustomerLink
from app.auth import AuthContext
from app.data.fixtures import load_customers
from app.routes import brokers

_REQUEST: Any = SimpleNamespace()


def _user() -> AuthContext:
    return AuthContext(
        user_id="u1",
        email="a@clinic.test",
        org_id="o",
        groups=["onboarding:user"],
        access_token="t",
    )


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Scoping on, an external caller linked to the first fixture customer; counts the reads."""
    mine = load_customers()[0]
    calls: list[str] = []

    async def resolve_link(user: AuthContext) -> CustomerLink:
        calls.append("own_customer_read")
        return CustomerLink(
            customer_code=mine.id, customer_name=mine.business_info.legal_name, role="member"
        )

    monkeypatch.setattr(access, "enforcement_enabled", lambda: True)
    monkeypatch.setattr(access, "is_internal", lambda user: False)
    monkeypatch.setattr(access, "resolve_link", resolve_link)
    return calls


@pytest.mark.asyncio
async def test_an_unknown_identifier_reads_the_callers_customer_once(reads: list[str]) -> None:
    assert await brokers._visible_to(None, _user(), _REQUEST) is None
    assert reads == ["own_customer_read"]


@pytest.mark.asyncio
async def test_another_customers_identifier_costs_the_same_and_answers_the_same(
    reads: list[str],
) -> None:
    other = load_customers()[1]
    assert await brokers._visible_to(other, _user(), _REQUEST) is None
    assert reads == ["own_customer_read"]  # identical work to the unknown case


@pytest.mark.asyncio
async def test_the_callers_own_customer_is_visible(reads: list[str]) -> None:
    mine = load_customers()[0]
    assert await brokers._visible_to(mine, _user(), _REQUEST) is mine
    assert reads == ["own_customer_read"]


@pytest.mark.asyncio
async def test_staff_and_unscoped_mode_see_everything_without_a_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = load_customers()[1]
    monkeypatch.setattr(access, "enforcement_enabled", lambda: False)
    assert await brokers._visible_to(other, _user(), _REQUEST) is other
