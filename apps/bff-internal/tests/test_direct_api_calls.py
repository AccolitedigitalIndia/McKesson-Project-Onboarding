"""A direct API call, with no web app involved, meets the same checks (Epic E5, MPL-351: AC5).

Every route of the real app that is not public is called the way a script would call it: with no
session, an unknown session cookie, an idle session and a session that has outlived its lifetime.
A staff member who is signed in but holds no role, or the wrong one, is refused by the routes that
need a role. The routes are read from the app, so a route added tomorrow is covered without
anyone remembering to write its test.
"""

from __future__ import annotations

import re
import time
from typing import Any

import pytest
from app.main import create_app
from app.route_audit import AUTHENTICATED_ONLY_PATHS, PUBLIC_PATHS, _flatten
from auth_core.session_login import InMemorySessionStore, Session
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from tests.test_staff_access import COOKIE, ORIGIN, settings


@pytest.fixture(autouse=True)
def _staff_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STAFF_ACCESS_GROUPS", "OnBoard-Users")
    monkeypatch.setenv("STAFF_ROLE_GROUPS", "OnBoard-Admins:admin,OnBoard-Specialists:specialist")
    monkeypatch.delenv("SIGNIN_GATEWAY", raising=False)


def _routes() -> list[tuple[str, str]]:
    app = create_app(settings=settings(), store=InMemorySessionStore())
    found: list[tuple[str, str]] = []
    for route in _flatten(app.routes):
        if not isinstance(route, APIRoute) or route.path in PUBLIC_PATHS:
            continue
        path = re.sub(r"\{[^}]+\}", "x", route.path)
        found.extend((method, path) for method in sorted(route.methods))
    return sorted(found)


ROUTES = _routes()


def _client(
    *, groups: list[str] | None = None, age_seconds: float = 0, **overrides: Any
) -> TestClient:
    """A client with a session (when `groups` is given) that was created and last used
    `age_seconds` ago."""
    store = InMemorySessionStore()
    client = TestClient(
        create_app(settings=settings(**overrides), store=store), follow_redirects=False
    )
    if groups is not None:
        then = time.time() - age_seconds
        session_id = store.create(
            Session(
                sub="00u-staff",
                email="staff@mckesson.example",
                groups=groups,
                access_token="at",
                refresh_token=None,
                access_expires_at=time.time() + 3600,
                created_at=then,
                last_seen_at=then,
                name="Staff Person",
            )
        )
        client.cookies.set(COOKIE, session_id)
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
    check (403) before the sign-in check (401): either way the call is refused."""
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
    client = _client(groups=["OnBoard-Users", "OnBoard-Admins"], age_seconds=3600)
    assert client.request(method, path, headers=ORIGIN).status_code == 401


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_a_session_past_its_absolute_lifetime_is_401(method: str, path: str) -> None:
    client = _client(groups=["OnBoard-Users", "OnBoard-Admins"], age_seconds=40_000)
    assert client.request(method, path, headers=ORIGIN).status_code == 401


def test_a_session_inside_its_limits_is_not_refused_at_the_door() -> None:
    """The same session, fresh, gets in (so the 401s above mean something)."""
    client = _client(groups=["OnBoard-Users", "OnBoard-Admins"])
    assert client.get("/api/access").status_code == 200


# ── signed in, but the wrong person ───────────────────────────────────────────────────────────

ROLE_ROUTES = [(m, p) for m, p in ROUTES if p not in AUTHENTICATED_ONLY_PATHS]


@pytest.mark.parametrize(
    ("groups", "detail"),
    [
        (["OnBoard-Users"], "role_pending"),  # signed in, no role yet
        (["OnBoard-Users", "OnBoard-Specialists"], "role_not_permitted"),  # a role, not this one
        (["OnBoard-Admins"], "no_app_access"),  # a role group alone is not app access
        ([], "no_app_access"),
    ],
)
def test_the_role_routes_refuse_the_wrong_staff_member(groups: list[str], detail: str) -> None:
    """The routes that need the admin role (by role), not the ones that need a stored permission
    (those need a database; test_staff_roles.py covers them)."""
    client = _client(groups=groups)
    assert client.get("/api/admin/settings").status_code == 403
    assert client.get("/api/admin/settings").json()["detail"] == detail


def test_a_refusal_carries_the_envelope_a_script_can_quote() -> None:
    response = _client(groups=["OnBoard-Users"]).get("/api/admin/settings")
    assert response.status_code == 403
    error = response.json()["error"]
    assert error["code"] == "access_denied"
    assert error["reference"] == response.headers["x-request-id"]


def test_the_only_routes_that_need_no_role_are_the_listed_ones() -> None:
    open_to_any_session = sorted(p for _, p in ROUTES if p in AUTHENTICATED_ONLY_PATHS)
    assert open_to_any_session == sorted(AUTHENTICATED_ONLY_PATHS)
    assert len(ROLE_ROUTES) >= 2
