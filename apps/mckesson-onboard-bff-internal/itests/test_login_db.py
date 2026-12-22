"""Staff sign in through the database session backend (ADR-0006, D5, A1): the whole callback, on
real PostgreSQL with a fake Okta.

Staff are pre-provisioned: a sign-in that matches no single existing internal row is refused and
nothing is created. A person with a row but no role gets no session and lands on the "role being
set up" page. Skipped unless TEST_DATABASE_URL is set (see conftest.py).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import pytest_asyncio
from app.main import create_app
from auth_core.oidc import jwks_clients
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from jwt import PyJWKClient
from jwt.algorithms import RSAAlgorithm
from session_login.backend import SessionCoreBackend
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.db_fixtures import (
    EMAIL,
    FakeOkta,
    _scalar,
    _sessions,
    _settings,
    _user,
    load_matrix,
)
from testing.support import COOKIE, WEB_ORIGIN

FAILURE = "http://localhost:5173/login/error?who=staff"


@pytest_asyncio.fixture
async def chain(
    engine: AsyncEngine,
    staff_backend: SessionCoreBackend,
    okta: FakeOkta,
    rsa_key: rsa.RSAPrivateKey,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[tuple[httpx.AsyncClient, FastAPI]]:
    # The ID token is verified against Okta's key set: serve ours.
    jwk = json.loads(RSAAlgorithm.to_jwk(rsa_key.public_key()))
    jwk.update({"kid": "k1", "alg": "RS256", "use": "sig"})
    monkeypatch.setattr(PyJWKClient, "fetch_data", lambda _self: {"keys": [jwk]})
    jwks_clients.clear()
    await load_matrix(engine)

    cfg = replace(_settings(), cookie_name=COOKIE, web_origin=WEB_ORIGIN, login_failure_url=FAILURE)
    app = create_app(
        settings=cfg,
        http_client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(okta.handler)),
    )
    app.state.session_login.backend = staff_backend
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=WEB_ORIGIN
    ) as client:
        yield client, app
    jwks_clients.clear()


async def _sign_in(client: httpx.AsyncClient, okta: FakeOkta) -> httpx.Response:
    started = await client.get("/auth/login")
    assert started.status_code == 302
    query = parse_qs(urlsplit(started.headers["location"]).query)
    okta.nonce = query["nonce"][0]
    return await client.get("/auth/callback", params={"code": "c", "state": query["state"][0]})


async def _users_with_email() -> int:
    return int(
        await _scalar('SELECT count(*) FROM onboard."user" WHERE lower(email) = lower(:e)', e=EMAIL)
    )


async def test_unprovisioned_staff_is_refused_and_not_created(
    chain: tuple[httpx.AsyncClient, FastAPI],
    okta: FakeOkta,
) -> None:
    client, _ = chain
    # Nobody with this email has a row: a valid Okta sign-in is not enough.
    done = await _sign_in(client, okta)

    assert done.status_code == 302
    assert done.headers["location"].startswith(f"{FAILURE}&ref=MCK-AUTH-")
    assert COOKIE not in client.cookies
    assert await _sessions() == 0
    assert await _users_with_email() == 0  # never created (D5)
    # The browser keeps no session: the next call is refused at the door.
    assert (await client.get("/api/access")).status_code == 401


async def test_provisioned_staff_without_role_gets_no_session_and_the_failure_screen(
    chain: tuple[httpx.AsyncClient, FastAPI],
    okta: FakeOkta,
) -> None:
    client, _ = chain
    await _user(role=None)  # a row an administrator created, with no role yet

    done = await _sign_in(client, okta)

    # A plain refusal, like any other: the failure screen with a reference, not a special page.
    assert done.status_code == 302
    assert done.headers["location"].startswith(f"{FAILURE}&ref=MCK-AUTH-")
    assert COOKIE not in client.cookies
    assert await _sessions() == 0  # session-core refused the sign-in: no session row either
    assert (await client.get("/api/access")).status_code == 401


async def test_staff_with_role_gets_session_and_cookie_scoped(
    chain: tuple[httpx.AsyncClient, FastAPI],
    okta: FakeOkta,
) -> None:
    client, _ = chain
    uid = await _user(role="portal.admin")

    done = await _sign_in(client, okta)

    assert done.status_code == 302 and done.headers["location"] == f"{WEB_ORIGIN}/"
    cookies = [c for c in done.headers.get_list("set-cookie") if c.startswith(f"{COOKIE}=")]
    assert len(cookies) == 1  # this BFF's own cookie, and nothing named like the customer's
    lowered = cookies[0].lower()
    assert "httponly" in lowered and "path=/" in lowered and "samesite=lax" in lowered
    assert not any(
        c.startswith("bff_customer_session=") for c in done.headers.get_list("set-cookie")
    )
    assert await _sessions() == 1
    assert await _scalar("SELECT user_uid::text FROM onboard.user_session") == uid

    access = await client.get("/api/access")
    assert access.status_code == 200
    assert access.json()["status"] == "granted" and "admin" in access.json()["roles"]
    assert await _users_with_email() == 1  # signing in created nothing


async def test_disabled_staff_is_refused(
    chain: tuple[httpx.AsyncClient, FastAPI],
    okta: FakeOkta,
) -> None:
    client, _ = chain
    uid = await _user(role="portal.admin", status="disabled")

    done = await _sign_in(client, okta)

    assert done.headers["location"].startswith(f"{FAILURE}&ref=MCK-AUTH-")
    assert COOKIE not in client.cookies and await _sessions() == 0
    # Nothing is changed on the row: a sign-in never activates anyone.
    assert await _scalar('SELECT status FROM onboard."user" WHERE uid = :u', u=uid) == "disabled"


async def test_a_customer_cannot_sign_in_to_the_staff_bff(
    chain: tuple[httpx.AsyncClient, FastAPI],
    okta: FakeOkta,
) -> None:
    client, _ = chain
    # An active customer with the same verified email and a primary-contact role.
    uid = await _user(user_type="external", uid=None)

    done = await _sign_in(client, okta)

    assert done.headers["location"].startswith(f"{FAILURE}&ref=MCK-AUTH-")
    assert COOKIE not in client.cookies and await _sessions() == 0
    # Their row was not linked to this Okta identity by a sign-in at the wrong BFF.
    assert (
        await _scalar("SELECT okta_user_id FROM onboard.user_addon_info WHERE user_uid = :u", u=uid)
        is None
    )
