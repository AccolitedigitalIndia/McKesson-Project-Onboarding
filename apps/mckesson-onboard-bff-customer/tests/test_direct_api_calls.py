"""A direct API call, with no web app involved, meets the same checks (Epic E5, MPL-351: AC5).

Every route of the real app that is not public is called the way a script would call it, with no
credentials, a garbage token, an expired token, a token with a bad signature, a token for another
audience or issuer, and an unknown session cookie. The routes are read from the app, so a route
added tomorrow is covered without anyone remembering to write its test.

These run in production mode (real token verification against a fake key set); mock mode, which
accepts any token-shaped value, cannot be switched on outside development (see test_main.py).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from typing import Any

import jwt
import pytest
from app import auth
from app.limiter import limiter
from app.main import app, create_app
from authz_core import declaration_of
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from jwt import PyJWKClient
from jwt.algorithms import RSAAlgorithm

KID = "direct-kid"
ISSUER = "https://issuer.test/"
AUDIENCE = "https://api.lasso.test"
JWKS_URL = "https://issuer.test/.well-known/jwks.json"
COOKIE = "bff_customer_session"


@pytest.fixture(autouse=True)
def _trust_test_tokens() -> None:
    """Override the suite's stand-in: these tests verify real signatures against a JWKS."""


@pytest.fixture(autouse=True)
def _production(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("OIDC_JWKS_URL", JWKS_URL)
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_AUDIENCE", AUDIENCE)
    monkeypatch.delenv("OIDC_CLIENT_ID", raising=False)
    auth._jwks_clients.clear()
    limiter.reset()  # ~100 calls from one address would otherwise meet the rate limit
    yield
    auth._jwks_clients.clear()
    limiter.reset()


@pytest.fixture(scope="module")
def rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def _jwks(monkeypatch: pytest.MonkeyPatch, rsa_key: rsa.RSAPrivateKey) -> None:
    jwk = json.loads(RSAAlgorithm.to_jwk(rsa_key.public_key()))
    jwk.update({"kid": KID, "alg": "RS256", "use": "sig"})
    monkeypatch.setattr(PyJWKClient, "fetch_data", lambda _self: {"keys": [jwk]})


def _token(
    key: rsa.RSAPrivateKey,
    *,
    iss: str = ISSUER,
    aud: str = AUDIENCE,
    exp_offset: int = 3600,
    kid: str = KID,
) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": iss,
        "aud": aud,
        "sub": "user-123",
        "exp": now + exp_offset,
        "iat": now,
        "email": "caller@example.test",
        "groups": ["onboarding:user"],
        "org_id": "org-1",
    }
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


def _tampered(token: str) -> str:
    header, payload, signature = token.split(".")
    middle = len(signature) // 2
    flipped = "A" if signature[middle] != "A" else "B"
    return f"{header}.{payload}.{signature[:middle]}{flipped}{signature[middle + 1 :]}"


def _is_public(route: APIRoute) -> bool:
    declaration = declaration_of(route.endpoint)
    return declaration is not None and declaration.kind == "public"


def _protected_routes() -> list[tuple[str, str]]:
    """(method, path with the parameters filled in) for every route that is not public."""
    found: list[tuple[str, str]] = []
    for route in app.routes:
        if not isinstance(route, APIRoute) or _is_public(route):
            continue
        path = re.sub(r"\{[^}]+\}", "x", route.path)
        found.extend((method, path) for method in sorted(route.methods))
    return sorted(found)


ROUTES = _protected_routes()


def _call(method: str, path: str, headers: dict[str, str] | None = None, **kwargs: Any) -> int:
    with TestClient(app, raise_server_exceptions=False) as client:
        return client.request(method, path, headers=headers or {}, **kwargs).status_code


def test_the_routes_were_found() -> None:
    assert len(ROUTES) >= 15  # the real routes, not an empty list that would pass every test
    assert ("GET", "/me") in ROUTES
    assert ("POST", "/onboarding/x/action") in ROUTES


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_no_credentials_is_401(method: str, path: str) -> None:
    assert _call(method, path) == 401


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_a_garbage_token_is_401(method: str, path: str) -> None:
    for value in ("Bearer not-a-token", "Bearer a.b.c", "Bearer ", "Basic abc", "Bearer"):
        assert _call(method, path, {"Authorization": value}) == 401, value


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_an_expired_token_is_401(method: str, path: str, rsa_key: rsa.RSAPrivateKey) -> None:
    token = _token(rsa_key, exp_offset=-120)
    assert _call(method, path, {"Authorization": f"Bearer {token}"}) == 401


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_a_token_with_a_bad_signature_is_401(
    method: str, path: str, rsa_key: rsa.RSAPrivateKey
) -> None:
    token = _tampered(_token(rsa_key))
    assert _call(method, path, {"Authorization": f"Bearer {token}"}) == 401


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_a_token_for_another_audience_or_issuer_is_401(
    method: str, path: str, rsa_key: rsa.RSAPrivateKey
) -> None:
    for token in (
        _token(rsa_key, aud="https://some-other-api.test"),
        _token(rsa_key, iss="https://another-issuer.test/"),
        _token(rsa_key, kid="a-key-we-do-not-know"),
    ):
        assert _call(method, path, {"Authorization": f"Bearer {token}"}) == 401


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_an_unknown_session_cookie_is_401(method: str, path: str) -> None:
    with TestClient(app, raise_server_exceptions=False) as client:
        client.cookies.set(COOKIE, "a-session-id-nobody-issued")
        assert client.request(method, path).status_code == 401


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_a_cookie_does_not_rescue_a_bad_token(method: str, path: str) -> None:
    """Both sent, both worthless: still refused (the cookie must not widen what a token allows)."""
    with TestClient(app, raise_server_exceptions=False) as client:
        client.cookies.set(COOKIE, "a-session-id-nobody-issued")
        response = client.request(method, path, headers={"Authorization": "Bearer nope"})
    assert response.status_code == 401


def test_a_valid_token_is_not_refused_at_the_door(rsa_key: rsa.RSAPrivateKey) -> None:
    """The same call with a good token gets past authentication: the 401s above mean something."""
    token = _token(rsa_key)
    status = _call("GET", "/me", {"Authorization": f"Bearer {token}"})
    assert status != 401  # 503 here: no customer directory in the test; the point is "not 401"


# Every public route of the production API, spelled out. A route added anywhere else (even one that
# was meant to be protected) changes this set and fails the test until someone reads it and edits
# the list: a new public route is a decision, not an accident.
EXPECTED_PUBLIC = {
    ("GET", "/health"),
    ("GET", "/legal/{slug}"),
    ("GET", "/webhooks/okta/events"),  # Okta's one-time ownership check, secret-checked
    ("POST", "/webhooks/okta/events"),  # the event hook, secret-checked
    ("POST", "/auth/route"),
    ("GET", "/auth/whoami"),  # 404 outside development
    # auth-core's session routes: each reads the session cookie itself or starts one
    ("GET", "/auth/login"),
    ("GET", "/auth/callback"),
    ("POST", "/auth/logout"),
    ("GET", "/auth/session"),
    ("POST", "/auth/session/extend"),
    ("GET", "/auth/me"),
    # the app's own sign-in, activation and recovery screens (before there is a session)
    ("POST", "/auth/signin/identify"),
    ("POST", "/auth/signin/method"),
    ("POST", "/auth/signin/password"),
    ("POST", "/auth/signin/passkey"),
    ("POST", "/auth/signin/passkey/options"),
    # Lost passkey (3.11 / 3.12): before sign-in, so public like the rest of the sign-in flow.
    ("POST", "/auth/signin/passkey/lost"),
    ("POST", "/auth/signin/passkey/replace"),
    ("POST", "/auth/signin/passkey/replace/options"),
    ("POST", "/auth/signin/passkey/replace/skip"),
    ("POST", "/auth/signin/code"),
    ("POST", "/auth/signin/code/resend"),
    ("POST", "/auth/signin/cancel"),
    ("POST", "/auth/signin/resend-invitation"),
    # lost-passkey replacement (3.11 / 3.12): before a session, like the rest of this list
    ("POST", "/auth/signin/passkey/lost"),
    ("POST", "/auth/signin/passkey/replace/options"),
    ("POST", "/auth/signin/passkey/replace"),
    ("POST", "/auth/signin/passkey/replace/skip"),
    ("GET", "/auth/signin/state"),
    ("POST", "/auth/activation/start"),
    ("POST", "/auth/activation/continue"),
    ("POST", "/auth/activation/password"),
    ("POST", "/auth/activation/passkey"),
    ("POST", "/auth/activation/passkey/options"),
    ("POST", "/auth/activation/passkey/skip"),
    ("POST", "/auth/activation/mfa"),
    ("POST", "/auth/activation/mfa/resend"),
    ("POST", "/auth/activation/request-invitation"),
    ("POST", "/auth/activation/resend-invitation"),
    ("POST", "/auth/recovery/start"),
    ("POST", "/auth/recovery/token"),
    ("POST", "/auth/recovery/password"),
    ("POST", "/auth/recovery/resend"),
}


def test_the_public_routes_are_exactly_the_expected_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    # Built here under a controlled environment, not the module-level `app`, which reflects whatever
    # a developer's .env set at collection.
    monkeypatch.setenv("ENVIRONMENT", "local")
    public = {
        (method, route.path)
        for route in create_app().routes
        if isinstance(route, APIRoute) and _is_public(route)
        for method in route.methods
    }
    assert public == EXPECTED_PUBLIC, {
        "unexpected": sorted(public - EXPECTED_PUBLIC),
        "missing": sorted(EXPECTED_PUBLIC - public),
    }
