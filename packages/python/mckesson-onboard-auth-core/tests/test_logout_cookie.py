"""Signing out when the session store is down: the browser still loses its cookie."""

from __future__ import annotations

from auth_core.session_login import build_auth_router, install_session_login
from auth_core.session_login.settings import Settings
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

ISSUER = "https://idp.test/oauth2/default"
ORIGIN = "http://localhost:5173"


class _DownBackend:
    """Only `logout` is used by the route under test."""

    async def logout(self, cookie: str) -> None:
        raise HTTPException(status_code=503, detail="Service unavailable")


def _client() -> TestClient:
    settings = Settings(
        issuer=ISSUER,
        client_id="0oa",
        client_secret="s",
        redirect_uri=f"{ORIGIN}/auth/callback",
        web_origin=ORIGIN,
        cookie_name="bff_session",
        cookie_secure=False,
        session_idle_seconds=1800,
        session_absolute_seconds=28800,
    )
    app = FastAPI()
    install_session_login(
        app,
        default_cookie_name="bff_session",
        required=False,
        settings=settings,
        backend=_DownBackend(),  # type: ignore[arg-type]
    )
    app.include_router(build_auth_router())
    return TestClient(app)


def test_a_store_outage_on_logout_is_503_but_the_cookie_is_still_cleared() -> None:
    client = _client()
    client.cookies.set("bff_session", "the-secret")
    response = client.post("/auth/logout", headers={"Origin": ORIGIN})

    assert response.status_code == 503
    cleared = response.headers["set-cookie"].lower()
    assert "bff_session=" in cleared and "max-age=0" in cleared
