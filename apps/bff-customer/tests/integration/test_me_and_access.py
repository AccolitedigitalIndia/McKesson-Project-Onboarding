"""GET /me and customer-scoped access (Okta user -> customer link).

The link table is faked in memory here; the real Postgres implementation is
covered by tests/integration/test_customer_repo_postgres.py (needs a database).
"""

from __future__ import annotations

import time

import jwt
import pytest
from app import access
from app.data import customer_repo
from app.data.customer_repo import CustomerLink
from app.main import app
from fastapi.testclient import TestClient

PATEL = "cust-patel-ophthalmology"
MIDWEST = "cust-midwest-health-alliance"


class FakeLinks:
    def __init__(self) -> None:
        self.by_sub: dict[str, CustomerLink] = {}
        self.invites: dict[str, CustomerLink] = {}

    async def get_link_for_sub(self, sub: str) -> CustomerLink | None:
        return self.by_sub.get(sub)

    async def claim_invite(self, sub: str, email: str) -> CustomerLink | None:
        link = self.invites.pop(email.lower(), None)
        if link is not None:
            self.by_sub[sub] = link
        return link


@pytest.fixture
def links(monkeypatch: pytest.MonkeyPatch) -> FakeLinks:
    fake = FakeLinks()
    monkeypatch.setattr(customer_repo, "get_link_for_sub", fake.get_link_for_sub)
    monkeypatch.setattr(customer_repo, "claim_invite", fake.claim_invite)
    monkeypatch.setattr(access, "enforcement_enabled", lambda: True)
    return fake


def _headers(
    secret: str, sub: str, email: str, groups: list[str], uid: str | None = None
) -> dict[str, str]:
    now = int(time.time())
    claims = {
        "iss": "https://mock.okta.example/oauth2/default",
        "sub": sub,
        "aud": "api://default",
        "exp": now + 3600,
        "iat": now,
        "groups": groups,
        "email": email,
        "org_id": "org-mock-001",
    }
    if uid is not None:
        claims["uid"] = uid
    return {"Authorization": f"Bearer {jwt.encode(claims, secret, algorithm='HS256')}"}


def test_me_is_503_without_a_database(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/me", headers=mock_jwt_headers)
    assert r.status_code == 503


def test_me_requires_auth() -> None:
    with TestClient(app) as client:
        assert client.get("/me").status_code == 401


def test_me_claims_invite_on_first_login_then_resolves_by_sub(
    links: FakeLinks, mock_jwt_secret: str
) -> None:
    links.invites["dr@clinic.test"] = CustomerLink(PATEL, "Patel Retina", "owner")
    h = _headers(mock_jwt_secret, "00u-abc", "Dr@Clinic.test", ["onboarding:user"])
    with TestClient(app) as client:
        first = client.get("/me", headers=h).json()
        assert first == {
            "userId": "00u-abc",
            "email": "Dr@Clinic.test",
            "linked": True,
            "isInternal": False,
            "customerId": PATEL,
            "customerName": "Patel Retina",
            "role": "owner",
        }
        # Invite is consumed; the second call resolves purely by sub.
        assert links.invites == {}
        assert client.get("/me", headers=h).json()["customerId"] == PATEL


def test_me_unlinked_user(links: FakeLinks, mock_jwt_secret: str) -> None:
    h = _headers(mock_jwt_secret, "00u-new", "nobody@x.test", ["onboarding:user"])
    with TestClient(app) as client:
        body = client.get("/me", headers=h).json()
    assert body["linked"] is False
    assert body["customerId"] is None


def test_external_user_can_read_only_their_own_customer(
    links: FakeLinks, mock_jwt_secret: str
) -> None:
    links.by_sub["00u-abc"] = CustomerLink(PATEL, "Patel Retina", "owner")
    h = _headers(mock_jwt_secret, "00u-abc", "dr@clinic.test", ["onboarding:user"])
    with TestClient(app) as client:
        assert client.get(f"/customer/{PATEL}", headers=h).status_code == 200
        # Another customer: 404, not 403 (don't confirm it exists).
        assert client.get(f"/customer/{MIDWEST}", headers=h).status_code == 404
        assert client.get(f"/validation/{MIDWEST}", headers=h).status_code == 404
        assert client.get(f"/insights/{MIDWEST}", headers=h).status_code == 404


def test_unlinked_external_user_gets_404_on_any_customer(
    links: FakeLinks, mock_jwt_secret: str
) -> None:
    h = _headers(mock_jwt_secret, "00u-new", "nobody@x.test", ["onboarding:user"])
    with TestClient(app) as client:
        assert client.get(f"/customer/{PATEL}", headers=h).status_code == 404


def test_external_user_cannot_list_customers(links: FakeLinks, mock_jwt_secret: str) -> None:
    links.by_sub["00u-abc"] = CustomerLink(PATEL, "Patel Retina", "owner")
    h = _headers(mock_jwt_secret, "00u-abc", "dr@clinic.test", ["onboarding:user"])
    with TestClient(app) as client:
        assert client.get("/customers", headers=h).status_code == 403


def test_save_is_scoped_to_the_users_customer(links: FakeLinks, mock_jwt_secret: str) -> None:
    links.by_sub["00u-abc"] = CustomerLink(PATEL, "Patel Retina", "owner")
    h = _headers(mock_jwt_secret, "00u-abc", "dr@clinic.test", ["onboarding:user"])
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=h,
            json={"customerId": MIDWEST, "step": "verify", "data": {}},
        )
    assert r.status_code == 404


def test_internal_group_is_not_scoped(links: FakeLinks, mock_jwt_secret: str) -> None:
    h = _headers(mock_jwt_secret, "00u-staff", "staff@mckesson.test", ["onboarding:admin"])
    with TestClient(app) as client:
        assert client.get(f"/customer/{MIDWEST}", headers=h).status_code == 200
        assert len(client.get("/customers", headers=h).json()) >= 2
        me = client.get("/me", headers=h).json()
    assert me["isInternal"] is True
    assert me["linked"] is False


def test_internal_groups_env_override(
    links: FakeLinks, mock_jwt_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INTERNAL_GROUPS", "mck-staff, other")
    h = _headers(mock_jwt_secret, "00u-staff", "s@mckesson.test", ["mck-staff"])
    with TestClient(app) as client:
        assert client.get(f"/customer/{MIDWEST}", headers=h).status_code == 200


# --- email from the IdP's /userinfo when the access token has no email claim ---


def _userinfo_client(monkeypatch: pytest.MonkeyPatch, handler) -> list[str]:
    """Point access.py's HTTP client at a fake IdP; returns the requested URLs."""
    import httpx

    seen: list[str] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        assert request.headers["Authorization"] == "Bearer tok-123"
        return handler(request)

    real = httpx.AsyncClient
    monkeypatch.setattr(
        access.httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(record), **kw),
    )
    monkeypatch.setattr(access, "is_mock_mode", lambda: False)
    monkeypatch.setenv("OIDC_ISSUER", "https://idp.test/oauth2/default")
    return seen


def _no_email_user():
    from app.auth import AuthContext

    return AuthContext(user_id="00u-x", org_id="", email="", groups=[], access_token="tok-123")


async def test_userinfo_supplies_email_when_token_has_none(
    links: FakeLinks, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    seen = _userinfo_client(
        monkeypatch,
        lambda _r: httpx.Response(200, json={"email": "dr@clinic.test", "email_verified": True}),
    )
    links.invites["dr@clinic.test"] = CustomerLink(PATEL, "Patel Retina", "owner")
    link = await access.resolve_link(_no_email_user())
    assert link is not None and link.customer_code == PATEL
    assert seen == ["https://idp.test/oauth2/default/v1/userinfo"]


async def test_userinfo_unverified_email_is_never_used_to_claim(
    links: FakeLinks, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    _userinfo_client(
        monkeypatch,
        lambda _r: httpx.Response(200, json={"email": "dr@clinic.test", "email_verified": False}),
    )
    links.invites["dr@clinic.test"] = CustomerLink(PATEL, "Patel Retina", "owner")
    assert await access.resolve_link(_no_email_user()) is None
    assert "dr@clinic.test" in links.invites


async def test_userinfo_failure_means_unlinked_not_an_error(
    links: FakeLinks, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    _userinfo_client(monkeypatch, lambda _r: httpx.Response(500))
    assert await access.resolve_link(_no_email_user()) is None


def test_link_is_bound_to_okta_uid_not_the_email_sub(
    links: FakeLinks, mock_jwt_secret: str
) -> None:
    # Okta access tokens carry the login (an email) in `sub` and the permanent
    # user id in `uid`. The link must key on `uid` so a changed login can't
    # orphan it.
    links.invites["dr@clinic.test"] = CustomerLink(PATEL, "Patel Retina", "owner")
    h = _headers(
        mock_jwt_secret, "dr@clinic.test", "dr@clinic.test", ["onboarding:user"], uid="00u17abc"
    )
    with TestClient(app) as client:
        assert client.get("/me", headers=h).json()["customerId"] == PATEL
    assert list(links.by_sub) == ["00u17abc"]

    # Login renamed in Okta: `sub` changes, `uid` does not -> still linked.
    renamed = _headers(
        mock_jwt_secret,
        "new.name@clinic.test",
        "new.name@clinic.test",
        ["onboarding:user"],
        uid="00u17abc",
    )
    with TestClient(app) as client:
        assert client.get(f"/customer/{PATEL}", headers=renamed).status_code == 200
