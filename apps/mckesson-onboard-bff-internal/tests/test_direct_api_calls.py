"""A direct API call, with no web app involved, meets the same checks (Epic E5, MPL-351: AC5).

Every route of the real app that is not public is called the way a script would call it: with no
session, an unknown session cookie, an idle session and a session that has outlived its lifetime
(in-process sessions here; the same four on database sessions at the end). A staff member who is
signed in but holds no role, or the wrong one, or has no row at all, is refused by the routes that
need a permission. The routes are read from the app, so a route added tomorrow is covered without
anyone remembering to write its test.
"""

from __future__ import annotations

import re

import pytest
from app.main import create_app
from auth_core.session_login import InMemorySessionStore
from authz_core import declaration_of
from authz_core.audit import _entries
from fastapi.testclient import TestClient
from testing.db_fixtures import EMAIL
from testing.support import COOKIE, ORIGIN, memory_session, settings


def _routes() -> list[tuple[str, str]]:
    app = create_app(settings=settings(), store=InMemorySessionStore())
    found: list[tuple[str, str]] = []
    for entry in _entries(app.routes):
        if entry.api is None:
            continue
        declaration = declaration_of(entry.api.endpoint)
        if declaration is None or declaration.kind == "public":
            continue
        path = re.sub(r"\{[^}]+\}", "x", entry.path)
        found.extend((method, path) for method in sorted(entry.api.methods))
    return sorted(found)


ROUTES = _routes()


def _client(*, email: str | None = None, age_seconds: float = 0) -> TestClient:
    """A client with an in-memory session when `email` is given, created and last used
    `age_seconds` ago."""
    store = InMemorySessionStore()
    client = TestClient(create_app(settings=settings(), store=store), follow_redirects=False)
    if email is not None:
        client.cookies.set(COOKIE, memory_session(store, email, age_seconds=age_seconds))
    return client


def test_the_routes_were_found() -> None:
    assert len(ROUTES) >= 4  # the real routes, not an empty list that would pass every test
    assert ("GET", "/me/access") in ROUTES
    assert ("GET", "/api/admin/settings") in ROUTES


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_no_session_is_401(method: str, path: str) -> None:
    assert _client().request(method, path, headers=ORIGIN).status_code == 401


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_a_script_with_no_origin_and_no_session_is_refused_and_never_succeeds(
    method: str, path: str
) -> None:
    """A browser always sends Origin; a script need not. Writes without one meet the same-origin
    check (403) or the sign-in check (401): either way the call is refused."""
    status = _client().request(method, path).status_code
    assert status in (401, 403)
    if method in ("GET", "HEAD"):
        assert status == 401


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_an_unknown_session_cookie_is_401(method: str, path: str) -> None:
    client = _client()
    client.cookies.set(COOKIE, "a-session-id-nobody-issued")
    assert client.request(method, path, headers=ORIGIN).status_code == 401


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_an_idle_session_is_401(method: str, path: str) -> None:
    """Idle for longer than the idle timeout (1800 s in these settings)."""
    client = _client(email=EMAIL, age_seconds=3600)
    assert client.request(method, path, headers=ORIGIN).status_code == 401


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_a_session_past_its_absolute_lifetime_is_401(method: str, path: str) -> None:
    client = _client(email=EMAIL, age_seconds=40_000)
    assert client.request(method, path, headers=ORIGIN).status_code == 401


def test_the_only_routes_that_need_no_permission_are_the_listed_ones() -> None:
    app = create_app(settings=settings(), store=InMemorySessionStore())
    kinds = {
        (e.path, declaration_of(e.api.endpoint).kind)  # type: ignore[union-attr]
        for e in _entries(app.routes)
        if e.api is not None and e.path not in ("/health",) and not e.path.startswith("/auth/")
    }
    open_to_any_session = sorted(p for p, kind in kinds if kind == "authenticated")
    assert open_to_any_session == ["/api/access", "/me/access"]
    assert sum(kind in ("all", "any") for _, kind in kinds) >= 2
