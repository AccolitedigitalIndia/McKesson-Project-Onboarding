"""The database half of the direct-call checks (Epic E5, MPL-351: AC5): signed in, but the wrong
person, and the same bad credentials on database sessions. The routes come from the unit half."""

from __future__ import annotations

import httpx
import pytest
from app.main import create_app
from auth_core.session_login import InMemorySessionStore
from fastapi import FastAPI
from session_login.backend import SessionCoreBackend
from sqlalchemy.ext.asyncio import AsyncEngine
from structlog.testing import capture_logs
from testing.db_fixtures import (
    EMAIL,
    FakeOkta,
    _exec,
    _user,
    client_for,
    load_matrix,
    sign_in_staff,
)
from testing.support import memory_session, settings
from tests.test_direct_api_calls import ROUTES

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
