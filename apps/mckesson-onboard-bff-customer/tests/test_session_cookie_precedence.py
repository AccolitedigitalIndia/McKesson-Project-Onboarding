"""How the cookie path falls back to Bearer, and `is_internal` with no group list.

No database needed: the backends here are stubs. (The backend selection tests live with the
backend in packages/python/mckesson-onboard-session-login.)
"""

from __future__ import annotations

import jwt
import pytest
from app.access import is_internal
from app.auth import CurrentUser
from auth_core.oidc import AuthContext
from auth_core.session_login import TokenSet, install_session_login
from auth_core.session_login.settings import Settings
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

COOKIE = "bff_customer_session"
ISSUER = "https://idp.test/oauth2/default"


# -- is_internal with no group list ------------------------------------------------------------


def test_access_is_internal_honours_the_explicit_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_GROUPS", "onboarding:admin")
    staff = AuthContext(user_id="u", org_id="", email="", groups=[], is_internal=True)
    customer = AuthContext(user_id="u", org_id="", email="", groups=[], is_internal=False)
    assert is_internal(staff) and not is_internal(customer)


# -- cookie first, Bearer second ---------------------------------------------------------------


def _settings() -> Settings:
    return Settings(
        issuer=ISSUER,
        client_id="0oa",
        client_secret="s",
        redirect_uri="http://localhost/auth/callback",
        web_origin="http://localhost",
        authorize_url=f"{ISSUER}/v1/authorize",
        token_url=f"{ISSUER}/v1/token",
        revoke_url=f"{ISSUER}/v1/revoke",
        jwks_url=f"{ISSUER}/v1/keys",
        cookie_name=COOKIE,
        cookie_secure=False,
        session_idle_seconds=1800,
        session_absolute_seconds=28800,
    )


class StubBackend:
    def __init__(self, failure: HTTPException | None = None) -> None:
        self.failure = failure

    def cookie_max_age(self) -> int:
        return 60

    async def login(
        self, claims: dict[str, object], tokens: TokenSet, *, dpop_key: object = None
    ) -> str:
        return "cookie"

    async def authenticate(self, cookie: str) -> AuthContext:
        if self.failure is not None:
            raise self.failure
        return AuthContext(user_id="cookie-user", org_id="", email="", groups=[])

    async def logout(self, cookie: str) -> None:
        return None


def _client(backend: StubBackend) -> TestClient:
    app = FastAPI()
    install_session_login(
        app,
        default_cookie_name=COOKIE,
        required=False,
        settings=_settings(),
        backend=backend,
    )

    @app.get("/who")
    async def who(user: CurrentUser) -> dict[str, str]:
        return {"user_id": user.user_id}

    client = TestClient(app)
    client.cookies.set(COOKIE, "c")
    return client


def _bearer(secret: str) -> dict[str, str]:
    token = jwt.encode({"sub": "bearer-user", "email": "b@x.test", "groups": []}, secret, "HS256")
    return {"Authorization": f"Bearer {token}"}


def test_a_valid_cookie_wins_over_a_bearer_token(mock_jwt_secret: str) -> None:
    client = _client(StubBackend())
    resp = client.get("/who", headers=_bearer(mock_jwt_secret))
    assert resp.json() == {"user_id": "cookie-user"}


def test_an_invalid_cookie_still_falls_back_to_a_bearer_token(mock_jwt_secret: str) -> None:
    client = _client(StubBackend(HTTPException(status_code=401, detail="Not authenticated")))
    resp = client.get("/who", headers=_bearer(mock_jwt_secret))
    assert resp.status_code == 200 and resp.json() == {"user_id": "bearer-user"}


def test_a_session_store_outage_never_becomes_a_bearer_attempt(mock_jwt_secret: str) -> None:
    client = _client(StubBackend(HTTPException(status_code=503, detail="Service unavailable")))
    resp = client.get("/who", headers=_bearer(mock_jwt_secret))
    assert resp.status_code == 503  # not 200 from the Bearer token


def test_an_invalid_cookie_without_a_bearer_token_is_401() -> None:
    client = _client(StubBackend(HTTPException(status_code=401, detail="Not authenticated")))
    assert client.get("/who").status_code == 401
