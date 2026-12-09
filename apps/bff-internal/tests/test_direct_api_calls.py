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

import httpx
import pytest
from app.main import create_app
from auth_core.session_login import InMemorySessionStore
from authz_core import declaration_of
from authz_core.audit import _entries
from fastapi import FastAPI
from fastapi.testclient import TestClient
from session_login.backend import SessionCoreBackend
from sqlalchemy.ext.asyncio import AsyncEngine
from structlog.testing import capture_logs

from tests.db_fixtures import (
    EMAIL,
    FakeOkta,
    _exec,
    _user,
    client_for,
    load_matrix,
    sign_in_staff,
)
from tests.support import COOKIE, ORIGIN, memory_session, settings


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


# ── signed in, but the wrong person (a database, and a pre-provisioned row) ──────────────────


async def test_a_session_inside_its_limits_is_not_refused_at_the_door(engine: AsyncEngine) -> None:
    """The same session, fresh, for a person with a row and a role, gets in (so the 401s above
    mean something)."""
    await load_matrix(engine)
    await _user(email=EMAIL, role="portal.admin")
    store = InMemorySessionStore()
    app = create_app(settings=settings(), store=store)
    async with client_for(app, memory_session(store, EMAIL)) as client:
        assert (await client.get("/api/access")).status_code == 200


@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ("role_pending", "missing_permission"),  # a row, no role yet
        ("other_role", "missing_permission"),  # a role, not one that may manage roles
        ("no_row", "no_user_row"),  # signed in at the identity provider, never provisioned
    ],
)
async def test_the_permission_routes_refuse_the_wrong_staff_member(
    engine: AsyncEngine, scenario: str, reason: str
) -> None:
    await load_matrix(engine)
    if scenario == "role_pending":
        await _user(email=EMAIL, role=None)
    elif scenario == "other_role":
        await _user(email=EMAIL, role="credit.specialist")
    store = InMemorySessionStore()
    app = create_app(settings=settings(), store=store)
    async with client_for(app, memory_session(store, EMAIL)) as client:
        for method, path in ROUTES:
            if (method, path) == ("GET", "/api/access") or path == "/me/access":
                continue
            if path.startswith(("/workflow", "/wf-runner")):
                continue  # queue and task permissions, not roles.manage: test_authz_matrix.py
            with capture_logs() as logs:
                response = await client.request(method, path, json={} if method != "GET" else None)
            assert response.status_code == 403, (method, path)
            assert [e["reason"] for e in logs if e["event"] == "access_denied"] == [reason]


async def test_a_refusal_carries_the_envelope_a_script_can_quote(engine: AsyncEngine) -> None:
    await load_matrix(engine)
    await _user(email=EMAIL, role=None)
    store = InMemorySessionStore()
    app = create_app(settings=settings(), store=store)
    async with client_for(app, memory_session(store, EMAIL)) as client:
        response = await client.get("/api/admin/settings")
    assert response.status_code == 403
    error = response.json()["error"]
    assert error["code"] == "access_denied"
    assert error["reference"] == response.headers["x-request-id"]


# ── the same four bad credentials on database sessions ───────────────────────────────────────


@pytest.mark.parametrize(
    "credential", ["none", "unknown_cookie", "idle_session", "expired_session"]
)
async def test_direct_calls_bad_credentials_all_401(
    db_app: FastAPI,
    staff_backend: SessionCoreBackend,
    okta: FakeOkta,
    engine: AsyncEngine,
    credential: str,
) -> None:
    await load_matrix(engine)
    await _user(email=EMAIL, role="portal.admin")
    cookie: str | None = None
    if credential == "unknown_cookie":
        cookie = "a-session-id-nobody-issued"
    elif credential in ("idle_session", "expired_session"):
        cookie = await sign_in_staff(staff_backend, okta, EMAIL)
        if credential == "idle_session":
            await _exec("UPDATE onboard.user_session SET last_seen_at = now() - interval '1 day'")
        else:
            await _exec(
                "UPDATE onboard.user_session SET created_at = now() - interval '2 days', "
                "expires_at = now() - interval '1 day'"
            )
    async with client_for(db_app, cookie) as client:
        for method, path in ROUTES:
            kwargs = {"json": {}} if method in ("POST", "PUT", "PATCH") else {}
            response: httpx.Response = await client.request(method, path, **kwargs)  # type: ignore[arg-type]
            assert response.status_code == 401, (credential, method, path)
    # The same session, signed in fresh, is let in: the 401s above are about the credential.
    fresh = await sign_in_staff(staff_backend, okta, EMAIL)
    async with client_for(db_app, fresh) as client:
        assert (await client.get("/api/access")).status_code == 200
