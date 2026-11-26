"""The SessionBackend contract, checked against the in-memory backend.

Another backend (sessions in a database) is expected to honour the same behaviour; its own
tests live with the code that provides it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import httpx
import pytest
from auth_core.session_login import InMemoryBackend, InMemorySessionStore, Session
from auth_core.session_login.oidc_client import TokenSet
from auth_core.session_login.settings import Settings
from fastapi import HTTPException

ISSUER = "https://idp.test/oauth2/default"
CLAIMS: dict[str, object] = {
    "sub": "00u1",
    "uid": "00u1",
    "email": "a@example.test",
    "name": "Ada Example",
    "groups": ["g1"],
}
TOKENS = TokenSet(access_token="at", id_token="it", refresh_token="rt", expires_in=3600)


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "issuer": ISSUER,
        "client_id": "0oa-test",
        "client_secret": "s3cret",
        "redirect_uri": "http://localhost/auth/callback",
        "web_origin": "http://localhost",
        "authorize_url": f"{ISSUER}/v1/authorize",
        "token_url": f"{ISSUER}/v1/token",
        "revoke_url": f"{ISSUER}/v1/revoke",
        "jwks_url": f"{ISSUER}/v1/keys",
        "cookie_secure": False,
        "session_idle_seconds": 1800,
        "session_absolute_seconds": 28800,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


class Harness:
    def __init__(self, settings: Settings | None = None) -> None:
        self.store = InMemorySessionStore()
        self.revoked: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.revoked.append(request.content.decode())
            return httpx.Response(200)

        self.backend = InMemoryBackend(
            self.store,
            lambda: settings or _settings(),
            lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )

    def run(self, coro_fn: Callable[[], object]) -> object:
        return asyncio.run(coro_fn())  # type: ignore[arg-type]


def test_login_then_authenticate_returns_the_user() -> None:
    h = Harness()
    cookie = asyncio.run(h.backend.login(CLAIMS, TOKENS))
    ctx = asyncio.run(h.backend.authenticate(cookie))

    assert ctx.user_id == "00u1"
    assert ctx.idp_user_id == "00u1"
    assert ctx.email == "a@example.test"
    assert ctx.name == "Ada Example"
    assert ctx.groups == ["g1"]
    assert ctx.is_internal is None  # decided from groups, as before


def test_cookie_lifetime_is_the_absolute_session_lifetime() -> None:
    assert Harness(_settings(session_absolute_seconds=123)).backend.cookie_max_age() == 123


def test_unknown_cookie_is_401() -> None:
    h = Harness()
    with pytest.raises(HTTPException) as e:
        asyncio.run(h.backend.authenticate("nope"))
    assert e.value.status_code == 401


def _age(h: Harness, cookie: str, **fields: float) -> None:
    session: Session | None = h.store.get(cookie)
    assert session is not None
    for name, delta in fields.items():
        setattr(session, name, getattr(session, name) - delta)


def test_idle_session_is_401_and_removed() -> None:
    h = Harness(_settings(session_idle_seconds=60))
    cookie = asyncio.run(h.backend.login(CLAIMS, TOKENS))
    _age(h, cookie, last_seen_at=120)

    with pytest.raises(HTTPException) as e:
        asyncio.run(h.backend.authenticate(cookie))

    assert e.value.status_code == 401
    assert h.store.get(cookie) is None


def test_session_past_its_maximum_life_is_401() -> None:
    h = Harness(_settings(session_absolute_seconds=60))
    cookie = asyncio.run(h.backend.login(CLAIMS, TOKENS))
    _age(h, cookie, created_at=120)

    with pytest.raises(HTTPException) as e:
        asyncio.run(h.backend.authenticate(cookie))
    assert e.value.status_code == 401


def test_logout_ends_the_session_and_revokes_both_tokens() -> None:
    h = Harness()
    cookie = asyncio.run(h.backend.login(CLAIMS, TOKENS))

    asyncio.run(h.backend.logout(cookie))

    with pytest.raises(HTTPException):
        asyncio.run(h.backend.authenticate(cookie))
    assert len(h.revoked) == 2
    assert any("refresh_token" in body for body in h.revoked)
    assert any("access_token" in body for body in h.revoked)


def test_logout_of_an_unknown_cookie_does_nothing() -> None:
    h = Harness()
    asyncio.run(h.backend.logout("nope"))
    assert h.revoked == []


def test_session_status_reports_the_time_left_and_reading_it_is_not_activity() -> None:
    h = Harness()
    cookie = asyncio.run(h.backend.login(CLAIMS, TOKENS))
    _age(h, cookie, last_seen_at=100)  # idle for 100 s
    session = h.store.get(cookie)
    assert session is not None
    seen_before = session.last_seen_at

    status = asyncio.run(h.backend.session_status(cookie, extend=False))

    assert status["idleExpiresIn"] <= 1800 - 100 and status["warningSeconds"] == 300
    assert status["expiresIn"] == min(status["idleExpiresIn"], status["absoluteExpiresIn"])
    assert session.last_seen_at == seen_before  # polling does not keep an idle session alive


def test_session_status_with_extend_counts_as_activity() -> None:
    h = Harness()
    cookie = asyncio.run(h.backend.login(CLAIMS, TOKENS))
    _age(h, cookie, last_seen_at=100)
    session = h.store.get(cookie)
    assert session is not None
    seen_before = session.last_seen_at

    status = asyncio.run(h.backend.session_status(cookie, extend=True))

    assert session.last_seen_at > seen_before
    assert status["idleExpiresIn"] >= 1800 - 2  # the idle timer restarted


def test_session_status_of_an_unknown_session_is_401() -> None:
    h = Harness()
    for extend in (False, True):
        with pytest.raises(HTTPException) as e:
            asyncio.run(h.backend.session_status("nope", extend=extend))
        assert e.value.status_code == 401
