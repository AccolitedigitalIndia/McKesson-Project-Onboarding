"""Login, callback, session, refresh and logout against a mocked Okta.

Okta's token/revoke endpoints are an httpx MockTransport; the ID token is signed
with a throwaway RSA key and PyJWKClient.fetch_data is patched, so nothing here
touches the network.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from app.main import create_app
from auth_core.oidc import jwks_clients
from auth_core.session_login import InMemorySessionStore
from auth_core.session_login.settings import ConfigError, Settings, load_settings, resolve_endpoints
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt import PyJWKClient
from jwt.algorithms import RSAAlgorithm

ISSUER = "https://workforce.okta.test/oauth2/default"
CLIENT_ID = "0oa-internal"
WEB_ORIGIN = "http://localhost:5174"
KID = "kid-1"
SESSION_COOKIE = "bff_internal_session"  # the default cookie name


@pytest.fixture(scope="module")
def rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def _jwks(monkeypatch: pytest.MonkeyPatch, rsa_key: rsa.RSAPrivateKey) -> Any:
    jwk = json.loads(RSAAlgorithm.to_jwk(rsa_key.public_key()))
    jwk.update({"kid": KID, "alg": "RS256", "use": "sig"})
    monkeypatch.setattr(PyJWKClient, "fetch_data", lambda _self: {"keys": [jwk]})
    jwks_clients.clear()
    yield
    jwks_clients.clear()


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "issuer": ISSUER,
        "client_id": CLIENT_ID,
        "client_secret": "s3cret-value",
        "redirect_uri": f"{WEB_ORIGIN}/auth/callback",
        "web_origin": WEB_ORIGIN,
        "authorize_url": f"{ISSUER}/v1/authorize",
        "token_url": f"{ISSUER}/v1/token",
        "revoke_url": f"{ISSUER}/v1/revoke",
        "jwks_url": f"{ISSUER}/v1/keys",
        "cookie_name": SESSION_COOKIE,
        "cookie_secure": False,
        "session_idle_seconds": 1800,
        "session_absolute_seconds": 28800,
    }
    values.update(overrides)
    return Settings(**values)


class FakeOkta:
    """Records requests and answers the token and revoke endpoints."""

    def __init__(self, rsa_key: rsa.RSAPrivateKey) -> None:
        self.rsa_key = rsa_key
        self.nonce = ""
        self.id_claims: dict[str, Any] = {}
        # Claims for the ID token a refresh returns; None returns no ID token.
        self.refresh_id_claims: dict[str, Any] | None = {}
        self.token_status = 200
        self.refresh_status = 200
        self.requests: list[tuple[str, dict[str, str]]] = []

    def id_token(self, *, refresh: bool = False) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "sub": "00u-staff-1",
            "email": "staff@mckesson.test",
            "name": "Staff User",
            "groups": ["Everyone", "onboarding:admin"],
            "iat": now,
            "exp": now + 3600,
        }
        if not refresh:
            claims["nonce"] = self.nonce  # Okta's refreshed ID tokens carry no nonce
        claims.update(self.refresh_id_claims if refresh else self.id_claims)
        return jwt.encode(claims, self.rsa_key, algorithm="RS256", headers={"kid": KID})

    def handler(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.requests.append((request.url.path, form))
        if request.url.path.endswith("/v1/revoke"):
            return httpx.Response(200)
        grant = form.get("grant_type")
        if grant == "refresh_token":
            if self.refresh_status != 200:
                return httpx.Response(self.refresh_status, json={"error": "invalid_grant"})
            body: dict[str, Any] = {
                "access_token": "access-2",
                "refresh_token": "refresh-2",
                "expires_in": 3600,
            }
            if self.refresh_id_claims is not None:
                body["id_token"] = self.id_token(refresh=True)
            return httpx.Response(200, json=body)
        if self.token_status != 200:
            return httpx.Response(self.token_status, json={"error": "invalid_grant"})
        return httpx.Response(
            200,
            json={
                "access_token": "access-1",
                "refresh_token": "refresh-1",
                "id_token": self.id_token(),
                "expires_in": 3600,
            },
        )

    def factory(self) -> Callable[[], httpx.AsyncClient]:
        return lambda: httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


@pytest.fixture
def okta(rsa_key: rsa.RSAPrivateKey) -> FakeOkta:
    return FakeOkta(rsa_key)


@pytest.fixture
def store() -> InMemorySessionStore:
    return InMemorySessionStore()


@pytest.fixture
def client(okta: FakeOkta, store: InMemorySessionStore) -> TestClient:
    app = create_app(settings=make_settings(), store=store, http_client_factory=okta.factory())
    return TestClient(app, follow_redirects=False)


def start_login(client: TestClient, okta: FakeOkta) -> dict[str, str]:
    resp = client.get("/auth/login")
    assert resp.status_code == 302
    query = {k: v[0] for k, v in parse_qs(urlparse(resp.headers["location"]).query).items()}
    okta.nonce = query["nonce"]
    return query


def sign_in(client: TestClient, okta: FakeOkta) -> dict[str, str]:
    query = start_login(client, okta)
    resp = client.get("/auth/callback", params={"code": "abc", "state": query["state"]})
    assert resp.status_code == 302, resp.text
    return query


def test_login_redirects_to_okta_with_state_nonce_and_pkce(
    client: TestClient, okta: FakeOkta
) -> None:
    resp = client.get("/auth/login")
    assert resp.status_code == 302
    url = urlparse(resp.headers["location"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == f"{ISSUER}/v1/authorize"
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert q["client_id"] == CLIENT_ID
    assert q["response_type"] == "code"
    assert q["redirect_uri"] == f"{WEB_ORIGIN}/auth/callback"
    assert q["code_challenge_method"] == "S256"
    assert q["state"] and q["nonce"] and q["code_challenge"]
    assert "openid" in q["scope"].split()


def test_full_login_sets_httponly_cookie_and_me_works(
    client: TestClient, okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    logged: list[tuple[str, dict[str, Any]]] = []

    class Spy:
        def info(self, event: str, **kw: Any) -> None:
            logged.append((event, kw))

        def warning(self, event: str, **kw: Any) -> None:
            logged.append((event, kw))

    monkeypatch.setattr("auth_core.session_login.auth_router.logger", Spy())

    query = start_login(client, okta)
    resp = client.get("/auth/callback", params={"code": "abc", "state": query["state"]})

    assert resp.status_code == 302
    assert resp.headers["location"] == f"{WEB_ORIGIN}/"
    set_cookie = resp.headers["set-cookie"]
    assert f"{SESSION_COOKIE}=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie
    # Tokens never reach the browser.
    assert "access-1" not in set_cookie and "refresh-1" not in set_cookie

    me = client.get("/auth/me")
    assert me.status_code == 200
    assert me.json() == {
        "sub": "00u-staff-1",
        "email": "staff@mckesson.test",
        "name": "Staff User",
        "groups": ["Everyone", "onboarding:admin"],
    }
    assert (
        "staff_login",
        {
            "sub": "00u-staff-1",
            "email": "staff@mckesson.test",
            "groups": ["Everyone", "onboarding:admin"],
            "refresh_token_issued": True,
        },
    ) in logged


def test_early_refresh_skew_refreshes_and_logs(
    okta: FakeOkta, store: InMemorySessionStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A skew larger than the token lifetime (3600s) refreshes on the first request.
    # In real Okta a skew of ~3500 refreshes about 100s after login, which lets a
    # refresh be tested without waiting an hour.
    logged: list[tuple[str, dict[str, Any]]] = []

    class Spy:
        def warning(self, event: str, **kw: Any) -> None:
            logged.append((event, kw))

        def info(self, event: str, **kw: Any) -> None:
            logged.append((event, kw))

    monkeypatch.setattr("auth_core.session_login.deps.logger", Spy())
    app = create_app(
        settings=make_settings(refresh_skew_seconds=3700),
        store=store,
        http_client_factory=okta.factory(),
    )
    early = TestClient(app, follow_redirects=False)
    sign_in(early, okta)

    assert early.get("/auth/me").status_code == 200

    path, form = okta.requests[-1]
    assert path.endswith("/v1/token")
    assert form["grant_type"] == "refresh_token"
    assert (
        "session_refreshed",
        {
            "sub": "00u-staff-1",
            "expires_in": 3600,
            "refresh_token_rotated": True,
            "groups_changed": False,
        },
    ) in logged


def test_code_exchange_sends_secret_and_matching_pkce_verifier(
    client: TestClient, okta: FakeOkta
) -> None:
    query = sign_in(client, okta)
    path, form = okta.requests[0]
    assert path.endswith("/v1/token")
    assert form["grant_type"] == "authorization_code"
    assert form["client_secret"] == "s3cret-value"
    digest = hashlib.sha256(form["code_verifier"].encode()).digest()
    assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == query["code_challenge"]


def assert_failure_redirect(resp: Any) -> None:
    """Login failures land on the sign-in failure screen with a support reference."""
    assert resp.status_code == 302
    location = resp.headers["location"]
    assert location.startswith(f"{WEB_ORIGIN}/login/error?ref=")
    assert re.fullmatch(r"MCK-AUTH-\d{5}", location.split("ref=", 1)[1])
    assert "set-cookie" not in resp.headers or "bff_internal_session=" not in resp.headers.get(
        "set-cookie", ""
    )


def test_callback_with_unknown_state_is_rejected(client: TestClient) -> None:
    resp = client.get("/auth/callback", params={"code": "abc", "state": "nope"})
    assert_failure_redirect(resp)


def test_callback_cannot_be_replayed(client: TestClient, okta: FakeOkta) -> None:
    query = sign_in(client, okta)
    again = client.get("/auth/callback", params={"code": "abc", "state": query["state"]})
    assert_failure_redirect(again)


def test_callback_without_code_or_with_idp_error(client: TestClient) -> None:
    assert_failure_redirect(client.get("/auth/callback", params={"state": "x"}))
    assert_failure_redirect(client.get("/auth/callback", params={"error": "access_denied"}))


@pytest.mark.parametrize(
    "claims",
    [
        {"nonce": "someone-elses-nonce"},
        {"iss": "https://customer.okta.test/oauth2/default"},
        {"aud": "0oa-some-other-app"},
        {"exp": int(time.time()) - 120},  # past the 60s clock allowance,
    ],
    ids=["wrong-nonce", "wrong-issuer", "wrong-audience", "expired"],
)
def test_bad_id_token_is_rejected(
    client: TestClient, okta: FakeOkta, claims: dict[str, Any]
) -> None:
    query = start_login(client, okta)
    okta.id_claims = claims
    resp = client.get("/auth/callback", params={"code": "abc", "state": query["state"]})
    assert_failure_redirect(resp)
    assert client.get("/auth/me").status_code == 401


def test_token_endpoint_failure_is_rejected(client: TestClient, okta: FakeOkta) -> None:
    query = start_login(client, okta)
    okta.token_status = 400
    resp = client.get("/auth/callback", params={"code": "abc", "state": query["state"]})
    assert_failure_redirect(resp)


def test_me_requires_a_session(client: TestClient) -> None:
    assert client.get("/auth/me").status_code == 401
    client.cookies.set(SESSION_COOKIE, "forged-value")
    assert client.get("/auth/me").status_code == 401


def test_idle_and_absolute_timeouts(
    client: TestClient, okta: FakeOkta, store: InMemorySessionStore
) -> None:
    sign_in(client, okta)
    session = next(iter(store._sessions.values()))
    session.last_seen_at -= 4000  # past the 1800s idle limit
    assert client.get("/auth/me").status_code == 401
    assert store._sessions == {}

    sign_in(client, okta)
    session = next(iter(store._sessions.values()))
    session.created_at -= 40000  # past the 28800s absolute limit
    assert client.get("/auth/me").status_code == 401


def test_expired_access_token_is_refreshed_and_rotated(
    client: TestClient, okta: FakeOkta, store: InMemorySessionStore
) -> None:
    sign_in(client, okta)
    session = next(iter(store._sessions.values()))
    session.access_expires_at = time.time() - 5

    assert client.get("/auth/me").status_code == 200
    path, form = okta.requests[-1]
    assert path.endswith("/v1/token")
    assert form["grant_type"] == "refresh_token"
    assert form["refresh_token"] == "refresh-1"
    assert session.access_token == "access-2"
    assert session.refresh_token == "refresh-2"
    assert session.access_expires_at > time.time() + 3000


def test_failed_refresh_ends_the_session(
    client: TestClient, okta: FakeOkta, store: InMemorySessionStore
) -> None:
    sign_in(client, okta)
    next(iter(store._sessions.values())).access_expires_at = time.time() - 5
    okta.refresh_status = 400
    assert client.get("/auth/me").status_code == 401
    assert store._sessions == {}


# --- Refreshed groups: a role change in Okta applies within one token lifetime ---


def _expire_access(store: InMemorySessionStore) -> Any:
    session = next(iter(store._sessions.values()))
    session.access_expires_at = time.time() - 5
    return session


def test_refresh_replaces_groups_with_the_refreshed_id_token(
    client: TestClient, okta: FakeOkta, store: InMemorySessionStore
) -> None:
    sign_in(client, okta)
    session = _expire_access(store)
    assert "onboarding:admin" in session.groups
    okta.refresh_id_claims = {"groups": ["Everyone"]}  # admin removed in Okta

    me = client.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["groups"] == ["Everyone"]
    assert session.groups == ["Everyone"]


@pytest.mark.parametrize(
    "refresh_claims",
    [
        None,  # no ID token in the refresh answer
        {"sub": "00u-someone-else"},
        {"aud": "0oa-some-other-app"},
        {"iss": "https://customer.okta.test/oauth2/default"},
        {"exp": int(time.time()) - 120},
    ],
    ids=["no-id-token", "other-user", "wrong-audience", "wrong-issuer", "expired"],
)
def test_refresh_without_a_valid_id_token_for_the_same_user_ends_the_session(
    client: TestClient,
    okta: FakeOkta,
    store: InMemorySessionStore,
    refresh_claims: dict[str, Any] | None,
) -> None:
    sign_in(client, okta)
    _expire_access(store)
    okta.refresh_id_claims = refresh_claims
    assert client.get("/auth/me").status_code == 401
    assert store._sessions == {}


# --- Login CSRF: the callback must return to the browser that started the login ---

LOGIN_COOKIE = f"{SESSION_COOKIE}-login"


def test_login_sets_a_short_lived_httponly_binding_cookie(client: TestClient) -> None:
    resp = client.get("/auth/login")
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    set_cookie = resp.headers["set-cookie"]
    assert set_cookie.startswith(f"{LOGIN_COOKIE}={state};")
    lowered = set_cookie.lower()
    assert "httponly" in lowered
    assert "samesite=lax" in lowered
    assert "max-age=600" in lowered
    assert "path=/" in lowered


def test_callback_clears_the_binding_cookie(client: TestClient, okta: FakeOkta) -> None:
    query = start_login(client, okta)
    resp = client.get("/auth/callback", params={"code": "abc", "state": query["state"]})
    assert resp.status_code == 302
    cleared = [c for c in resp.headers.get_list("set-cookie") if c.startswith(f"{LOGIN_COOKIE}=")]
    assert cleared and "max-age=0" in cleared[0].lower()


def test_forwarded_callback_does_not_sign_in_another_browser(
    client: TestClient, okta: FakeOkta, store: InMemorySessionStore
) -> None:
    # The attacker starts a login in their own browser and stops at the callback...
    query = start_login(client, okta)
    # ...then sends that callback URL to a victim, whose browser has no binding cookie.
    victim = TestClient(client.app, follow_redirects=False)
    resp = victim.get("/auth/callback", params={"code": "abc", "state": query["state"]})
    assert_failure_redirect(resp)
    assert store._sessions == {}
    assert victim.get("/auth/me").status_code == 401
    # No code exchange happened for the forwarded link.
    assert not [f for _, f in okta.requests if f.get("grant_type") == "authorization_code"]


def test_callback_with_a_different_binding_cookie_is_rejected(
    client: TestClient, okta: FakeOkta, store: InMemorySessionStore
) -> None:
    query = start_login(client, okta)
    client.cookies.set(LOGIN_COOKIE, "state-of-another-attempt")
    resp = client.get("/auth/callback", params={"code": "abc", "state": query["state"]})
    assert_failure_redirect(resp)
    assert store._sessions == {}


def test_logout_requires_same_origin_then_revokes_and_clears(
    client: TestClient, okta: FakeOkta, store: InMemorySessionStore
) -> None:
    sign_in(client, okta)

    assert client.post("/auth/logout").status_code == 403
    assert client.post("/auth/logout", headers={"Origin": "https://evil.test"}).status_code == 403
    assert store._sessions  # still signed in after the refused attempts

    resp = client.post("/auth/logout", headers={"Origin": WEB_ORIGIN})
    assert resp.status_code == 204
    assert store._sessions == {}
    revoked = [form for path, form in okta.requests if path.endswith("/v1/revoke")]
    assert {f["token_type_hint"] for f in revoked} == {"refresh_token", "access_token"}
    assert client.get("/auth/me").status_code == 401


def test_unconfigured_auth_returns_503() -> None:
    app = create_app(settings=None)
    assert TestClient(app, follow_redirects=False).get("/auth/login").status_code == 503


def test_secrets_are_not_in_repr() -> None:
    assert "s3cret-value" not in repr(make_settings())


def test_load_settings_requires_okta_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OKTA_ISSUER", "OKTA_CLIENT_ID", "OKTA_CLIENT_SECRET", "OKTA_REDIRECT_URI"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ConfigError):
        load_settings()


def test_load_settings_defaults_and_production_cookie_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OKTA_ISSUER", f"{ISSUER}/")
    monkeypatch.setenv("OKTA_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("OKTA_CLIENT_SECRET", "x")
    monkeypatch.setenv("OKTA_REDIRECT_URI", f"{WEB_ORIGIN}/auth/callback")
    monkeypatch.setenv("ENVIRONMENT", "local")
    settings = load_settings("bff_internal_session")
    assert settings.issuer == ISSUER
    assert settings.web_origin == WEB_ORIGIN
    # Endpoints stay empty here; they come from env overrides or Okta discovery.
    assert (settings.authorize_url, settings.token_url, settings.jwks_url) == ("", "", "")
    assert settings.scopes == "openid profile email offline_access"
    assert settings.cookie_name == "bff_internal_session"
    assert settings.post_login_url == f"{WEB_ORIGIN}/"
    assert settings.cookie_secure is False

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    with pytest.raises(ConfigError):
        load_settings()


def test_load_settings_reads_overrides_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OKTA_ISSUER", ISSUER)
    monkeypatch.setenv("OKTA_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("OKTA_CLIENT_SECRET", "x")
    monkeypatch.setenv("OKTA_REDIRECT_URI", f"{WEB_ORIGIN}/auth/callback")
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("OKTA_TOKEN_URL", "https://gw.test/token")
    monkeypatch.setenv("OKTA_SCOPES", "openid email")
    monkeypatch.setenv("SESSION_COOKIE_NAME", "__Host-staff")
    monkeypatch.setenv("POST_LOGIN_PATH", "/command-center")
    settings = load_settings("bff_internal_session")
    assert settings.token_url == "https://gw.test/token"
    assert settings.scopes == "openid email"
    assert settings.cookie_name == "__Host-staff"
    assert settings.post_login_url == f"{WEB_ORIGIN}/command-center"


def _discovery_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# The org authorization server keeps its endpoints under /oauth2/v1/, not <issuer>/v1/.
ORG_ISSUER = "https://workforce.okta.test"
ORG_DOC = {
    "issuer": ORG_ISSUER,
    "authorization_endpoint": f"{ORG_ISSUER}/oauth2/v1/authorize",
    "token_endpoint": f"{ORG_ISSUER}/oauth2/v1/token",
    "revocation_endpoint": f"{ORG_ISSUER}/oauth2/v1/revoke",
    "jwks_uri": f"{ORG_ISSUER}/oauth2/v1/keys",
}


def _bare_settings(**overrides: Any) -> Settings:
    base = make_settings(
        issuer=ORG_ISSUER, authorize_url="", token_url="", revoke_url="", jwks_url=""
    )
    return Settings(**{**base.__dict__, **overrides})


async def test_discovery_fills_endpoints_for_a_different_layout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/.well-known/openid-configuration"
        return httpx.Response(200, json=ORG_DOC)

    async with _discovery_client(handler) as client:
        resolved = await resolve_endpoints(client, _bare_settings())

    assert resolved.authorize_url == f"{ORG_ISSUER}/oauth2/v1/authorize"
    assert resolved.token_url == f"{ORG_ISSUER}/oauth2/v1/token"
    assert resolved.revoke_url == f"{ORG_ISSUER}/oauth2/v1/revoke"
    assert resolved.jwks_url == f"{ORG_ISSUER}/oauth2/v1/keys"


async def test_env_override_wins_over_discovery() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=ORG_DOC)

    async with _discovery_client(handler) as client:
        resolved = await resolve_endpoints(
            client, _bare_settings(token_url="https://gateway.test/token")
        )

    assert resolved.token_url == "https://gateway.test/token"
    assert resolved.authorize_url == f"{ORG_ISSUER}/oauth2/v1/authorize"


async def test_no_discovery_call_when_every_endpoint_is_set() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise AssertionError("discovery must not be called")

    async with _discovery_client(handler) as client:
        settings = make_settings()
        assert await resolve_endpoints(client, settings) is settings


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404),
        httpx.Response(200, json={**ORG_DOC, "issuer": "https://someone-else.test"}),
        httpx.Response(200, json={"issuer": ORG_ISSUER}),
    ],
    ids=["http-error", "issuer-mismatch", "missing-endpoints"],
)
async def test_failed_discovery_refuses_to_start_outside_dev(
    response: httpx.Response, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    async with _discovery_client(lambda _: response) as client:
        with pytest.raises(ConfigError):
            await resolve_endpoints(client, _bare_settings())


async def test_failed_discovery_falls_back_to_default_layout_in_dev(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    async with _discovery_client(lambda _: httpx.Response(404)) as client:
        resolved = await resolve_endpoints(client, _bare_settings())
    assert resolved.token_url == f"{ORG_ISSUER}/v1/token"
    assert resolved.jwks_url == f"{ORG_ISSUER}/v1/keys"


def test_custom_scopes_cookie_name_and_landing_are_honored(okta: FakeOkta) -> None:
    app = create_app(
        settings=make_settings(
            scopes="openid email",
            cookie_name="__Host-staff",
            post_login_path="/command-center",
        ),
        store=InMemorySessionStore(),
        http_client_factory=okta.factory(),
    )
    custom = TestClient(app, follow_redirects=False)

    query = start_login(custom, okta)
    assert query["scope"] == "openid email"
    resp = custom.get("/auth/callback", params={"code": "abc", "state": query["state"]})

    assert resp.headers["location"] == f"{WEB_ORIGIN}/command-center"
    assert "__Host-staff=" in resp.headers["set-cookie"]
    assert custom.get("/auth/me").status_code == 200
    custom.post("/auth/logout", headers={"Origin": WEB_ORIGIN})
    assert custom.get("/auth/me").status_code == 401


def test_login_passes_a_valid_login_hint_to_okta(client: TestClient) -> None:
    resp = client.get("/auth/login", params={"login_hint": " dr.patel@example.org "})
    q = {k: v[0] for k, v in parse_qs(urlparse(resp.headers["location"]).query).items()}
    assert q["login_hint"] == "dr.patel@example.org"


@pytest.mark.parametrize("hint", ["", "not-an-email", "a b@x.example", "a@b", "x" * 300 + "@x.io"])
def test_login_drops_an_unusable_login_hint(client: TestClient, hint: str) -> None:
    resp = client.get("/auth/login", params={"login_hint": hint})
    assert resp.status_code == 302
    q = parse_qs(urlparse(resp.headers["location"]).query)
    assert "login_hint" not in q


def test_login_without_a_hint_has_none(client: TestClient) -> None:
    q = parse_qs(urlparse(client.get("/auth/login").headers["location"]).query)
    assert "login_hint" not in q
