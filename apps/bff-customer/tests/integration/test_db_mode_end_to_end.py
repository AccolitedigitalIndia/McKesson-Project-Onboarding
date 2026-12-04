"""The whole chain, in process: Okta login -> auth-core callback -> session in the database ->
BFF mints a service token -> the service's shared interceptor -> routes.

Real PostgreSQL, a fake Okta (authorization-code exchange with a signed ID token, refresh, revoke),
the real `/auth/*` routes with `SessionCoreBackend`, and a small in-process FastAPI app that stands
in for the guarded service. Skipped unless TEST_DATABASE_URL is set (see db_fixtures.py).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Annotated, Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import pytest_asyncio
from app.db.engine import get_engine, get_sessionmaker
from app.service_calls import USER_SERVICE_AUDIENCE
from auth_core.oidc import jwks_clients
from auth_core.session_login import build_auth_router, install_session_login
from authz_core import (
    Caller,
    DbPermissionSource,
    Interceptor,
    assert_routes_declared,
    get_caller,
    public,
    requires,
)
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from jwt import PyJWKClient
from jwt.algorithms import RSAAlgorithm
from session_core.policy import SessionPolicy
from session_core.resolvers import ServiceTokenResolver, db_session_lookup
from session_core.tokens import ServiceTokenVerifier
from sqlalchemy import text

from tests.integration.db_fixtures import (  # noqa: F401  (fixtures used by this module)
    ISSUER,
    FakeOkta,
    _settings,
    _user,
    backend,
    db,
    migrated,
    okta,
    pytestmark,
    rsa_key,
    signing,
)

ORIGIN = "http://localhost"
COOKIE = "bff_customer_session"


class _Hop:
    """Where the BFF's outbound call goes: the guarded service app, set per test."""

    call: Any = None


def _forwarding_router() -> APIRouter:
    """Test-only: forward a signed-in user's request to the guarded service with a service token
    minted for them, the way a real BFF route does."""
    router = APIRouter()

    async def forward(request: Request, path: str) -> Response:
        state = request.app.state.session_login
        cookie = request.cookies.get(state.settings.cookie_name)
        if not cookie:
            raise HTTPException(status_code=401, detail="Not authenticated")
        token = await state.backend.service_token_for(cookie, USER_SERVICE_AUDIENCE)
        upstream = await _Hop.call(token, "GET", path)
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            media_type=upstream.headers.get("content-type", "application/json"),
        )

    @router.get("/demo/whoami")
    @public
    async def whoami(request: Request) -> Response:
        return await forward(request, "/demo/whoami")

    @router.get("/demo/admin-only")
    @public
    async def admin_only(request: Request) -> Response:
        return await forward(request, "/demo/admin-only")

    return router


def _guarded_service(public_pem: str) -> FastAPI:
    """What a service looks like with the interceptor registered app-wide and the audit passing."""
    sessionmaker = get_sessionmaker()
    resolver = ServiceTokenResolver(
        ServiceTokenVerifier({"k1": public_pem}, "bff-customer", "user-service"),
        db_session_lookup(sessionmaker),
        SessionPolicy.from_env({}),
    )
    interceptor = Interceptor(resolver, DbPermissionSource(sessionmaker))
    app = FastAPI(
        dependencies=[Depends(interceptor)], docs_url=None, redoc_url=None, openapi_url=None
    )

    def describe(caller: Caller) -> dict[str, object]:
        return {"permissions": sorted(caller.permissions), "user_type": caller.user_type}

    @app.get("/demo/whoami")
    @requires("case.view")
    async def whoami(caller: Annotated[Caller, Depends(get_caller)]) -> dict[str, object]:
        return describe(caller)

    @app.get("/demo/admin-only")
    @requires("user.manage")
    async def admin_only(caller: Annotated[Caller, Depends(get_caller)]) -> dict[str, object]:
        return describe(caller)

    @app.get("/health")
    @public
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    assert_routes_declared(app, docs_ok=False)  # the wiring leaves no route open
    return app


@pytest_asyncio.fixture
async def chain(
    db: None,  # noqa: F811
    backend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
    rsa_key: rsa.RSAPrivateKey,  # noqa: F811
    signing: tuple[str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[httpx.AsyncClient]:
    # The ID token is verified against Okta's key set: serve ours.
    jwk = json.loads(RSAAlgorithm.to_jwk(rsa_key.public_key()))
    jwk.update({"kid": "k1", "alg": "RS256", "use": "sig"})
    monkeypatch.setattr(PyJWKClient, "fetch_data", lambda _self: {"keys": [jwk]})
    jwks_clients.clear()

    app = FastAPI()
    settings = _settings()
    settings = type(settings)(
        **{
            **settings.__dict__,
            "cookie_name": COOKIE,
            "web_origin": ORIGIN,
            "session_cookie_persistent": False,  # the demo setting: closing the browser signs out
        }
    )
    install_session_login(
        app,
        default_cookie_name=COOKIE,
        required=False,
        settings=settings,
        http_client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(okta.handler)),
        backend=backend,
    )
    app.include_router(build_auth_router(login_event="customer_login"))
    app.include_router(_forwarding_router())

    # The BFF's outbound call goes to the guarded service app instead of the network.
    service = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_guarded_service(signing[1])), base_url="http://svc"
    )

    async def to_service(token: str, method: str, url: str) -> httpx.Response:
        return await service.request(
            method, urlsplit(url).path, headers={"Authorization": f"Bearer {token}"}
        )

    _Hop.call = staticmethod(to_service)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        yield client
    await service.aclose()
    jwks_clients.clear()


async def _sign_in(client: httpx.AsyncClient, okta: FakeOkta) -> httpx.Response:  # noqa: F811
    started = await client.get("/auth/login")
    assert started.status_code == 302
    query = parse_qs(urlsplit(started.headers["location"]).query)
    okta.nonce = query["nonce"][0]
    done = await client.get("/auth/callback", params={"code": "c", "state": query["state"][0]})
    assert done.status_code == 302, done.text
    assert COOKIE in client.cookies
    return done


async def test_sign_in_then_a_guarded_call_then_sign_out(
    chain: httpx.AsyncClient,
    okta: FakeOkta,  # noqa: F811
) -> None:
    # The staff member's row; the portal role an admin gave them grants case.view and user.manage.
    # Okta sends no groups: their email is what matches the sign-in to this row.
    uid = await _user()
    callback = await _sign_in(chain, okta)

    # SESSION_COOKIE_PERSISTENT=false: a browser-session cookie, so closing the browser drops it.
    # (The response also clears the short-lived login-binding cookie: look at the session cookie.)
    headers = [
        h.lower() for h in callback.headers.get_list("set-cookie") if h.startswith(f"{COOKIE}=")
    ]
    assert len(headers) == 1 and "httponly" in headers[0]
    assert "max-age" not in headers[0] and "expires" not in headers[0]

    me = await chain.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["sub"] == uid and me.json()["groups"] == []  # staff have no Okta id on file

    whoami = await chain.get("/demo/whoami")
    assert whoami.status_code == 200
    assert whoami.json() == {"permissions": ["case.view", "user.manage"], "user_type": "internal"}
    assert (await chain.get("/demo/admin-only")).status_code == 200

    out = await chain.post("/auth/logout", headers={"Origin": ORIGIN})
    assert out.status_code == 204
    chain.cookies.clear()  # the browser drops the cleared cookie
    assert (await chain.get("/auth/me")).status_code == 401
    assert okta.revoked == ["refresh_token"]


async def test_a_user_without_user_manage_is_refused_by_the_guard(
    chain: httpx.AsyncClient,
    okta: FakeOkta,  # noqa: F811
) -> None:
    await _user(role="ReadOnly")  # the portal role grants case.view only
    await _sign_in(chain, okta)

    assert (await chain.get("/demo/whoami")).status_code == 200
    assert (await chain.get("/demo/admin-only")).status_code == 403


async def test_an_expired_session_is_401_at_the_bff(
    chain: httpx.AsyncClient,
    okta: FakeOkta,  # noqa: F811
) -> None:
    await _user()
    await _sign_in(chain, okta)
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                "UPDATE onboard.user_session SET created_at = now() - interval '3 hours', "
                "expires_at = now() - interval '1 hour'"
            )
        )
    assert (await chain.get("/demo/whoami")).status_code == 401


async def test_an_unknown_person_cannot_sign_in(
    chain: httpx.AsyncClient,
    okta: FakeOkta,  # noqa: F811
) -> None:
    started = await chain.get("/auth/login")
    query = parse_qs(urlsplit(started.headers["location"]).query)
    okta.nonce = query["nonce"][0]

    done = await chain.get("/auth/callback", params={"code": "c", "state": query["state"][0]})

    # No user row, so no session: the browser lands on the sign-in failure screen with a support
    # reference (like every other failed sign-in), not on a bare error page.
    assert done.status_code == 302 and COOKIE not in chain.cookies
    location = done.headers["location"]
    assert "/login/error" in location and "ref=" in location
