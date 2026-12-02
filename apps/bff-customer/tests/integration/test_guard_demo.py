"""TEMPORARY: the BFF route that forwards to the user-service guard demo (removed with it)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.routes import guard_demo
from app.routes.guard_demo import router as demo_router
from auth_core.oidc import AuthContext
from auth_core.session_login import TokenSet, install_session_login
from auth_core.session_login.settings import Settings
from fastapi import FastAPI
from fastapi.testclient import TestClient

COOKIE = "bff_customer_session"
ISSUER = "https://idp.test/oauth2/default"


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


class MintingBackend:
    """Stands in for SessionCoreBackend: it can mint service tokens."""

    def __init__(self) -> None:
        self.minted: list[tuple[str, str]] = []

    def cookie_max_age(self) -> int:
        return 60

    async def login(
        self, claims: dict[str, object], tokens: TokenSet, *, dpop_key: object = None
    ) -> str:
        return "cookie"

    async def authenticate(self, cookie: str) -> AuthContext:
        return AuthContext(user_id="u", org_id="", email="", groups=[])

    async def logout(self, cookie: str) -> None:
        return None

    async def service_token_for(self, cookie: str, audience: str) -> str:
        self.minted.append((cookie, audience))
        return "service-token"


class PlainBackend:
    """The in-memory login: no service tokens."""

    def cookie_max_age(self) -> int:
        return 60

    async def login(
        self, claims: dict[str, object], tokens: TokenSet, *, dpop_key: object = None
    ) -> str:
        return "cookie"

    async def authenticate(self, cookie: str) -> AuthContext:
        return AuthContext(user_id="u", org_id="", email="", groups=[])

    async def logout(self, cookie: str) -> None:
        return None


def _client(backend: Any, *, cookie: str | None = "c") -> TestClient:
    app = FastAPI()
    install_session_login(
        app, default_cookie_name=COOKIE, required=False, settings=_settings(), backend=backend
    )
    app.include_router(demo_router)
    client = TestClient(app)
    if cookie:
        client.cookies.set(COOKIE, cookie)
    return client


def test_the_demo_forwards_the_service_response_with_a_token_for_user_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    async def fake_call(token: str, method: str, url: str) -> httpx.Response:
        seen.update(token=token, method=method, url=url)
        return httpx.Response(200, json={"permissions": ["case.view"]})

    monkeypatch.setattr(guard_demo, "call_service", fake_call)
    monkeypatch.setenv("USER_SERVICE_URL", "http://users.test")
    backend = MintingBackend()

    resp = _client(backend).get("/demo/whoami")

    assert resp.status_code == 200 and resp.json() == {"permissions": ["case.view"]}
    assert backend.minted == [("c", "user-service")]
    assert seen == {
        "token": "service-token",
        "method": "GET",
        "url": "http://users.test/demo/whoami",
    }


def test_the_demo_relays_a_refusal_from_the_service(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_call(token: str, method: str, url: str) -> httpx.Response:
        return httpx.Response(403, json={"detail": "Forbidden"})

    monkeypatch.setattr(guard_demo, "call_service", fake_call)
    assert _client(MintingBackend()).get("/demo/admin-only").status_code == 403


def test_the_demo_needs_a_session_cookie() -> None:
    assert _client(MintingBackend(), cookie=None).get("/demo/whoami").status_code == 401


def test_the_demo_is_not_found_without_service_tokens() -> None:
    assert _client(PlainBackend()).get("/demo/whoami").status_code == 404
