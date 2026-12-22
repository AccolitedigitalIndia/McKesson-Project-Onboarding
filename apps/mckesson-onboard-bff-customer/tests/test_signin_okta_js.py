"""okta_js sign-in transport: the browser signs in with Okta, the BFF starts and completes it.

Okta's token endpoint is a MockTransport and its key set is served from a synthetic RSA
key, so no network is used. Covers the staff handoff, the transaction binding (cookie and
state), session fixation, single use of an attempt, provider failures, and that codes and
verifiers never reach the logs.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from app.limiter import limiter
from app.main import create_app
from app.signin import install_signin
from app.signin.config import EnumerationMode, SigninConfig
from app.signin.okta_idx_gateway import OktaIdxGateway
from auth_core.oidc import jwks_clients
from auth_core.session_login import (
    ConfigError,
    InMemorySessionStore,
    Session,
    Settings,
    install_session_login,
)
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt import PyJWKClient
from jwt.algorithms import RSAAlgorithm

WEB_ORIGIN = "http://localhost:5173"
COOKIE = "bff_customer_session"
TXN_COOKIE = f"{COOKIE}_signin"
ORIGIN = {"origin": WEB_ORIGIN}

ISSUER = "https://customer.okta.example.test/oauth2/default"
CLIENT_ID = "0oaCUSTOMER"
USER = "amit.patel@patelophthalmology.example"
STAFF = "someone@mckesson.example"
STAFF_URL = "http://localhost:8001/auth/login"

INTERACTION_CODE = "INTERACTION-CODE-SECRET-xyz"
VERIFIER = "v" * 20 + "VERIFIER-SECRET" + "w" * 20  # 55 chars, within PKCE's 43..128


class FakeOkta:
    def __init__(self, rsa_key: rsa.RSAPrivateKey) -> None:
        self.key = rsa_key
        self.mode = "ok"  # ok | reject | bad_issuer
        self.token_requests: list[dict[str, str]] = []
        self.claim_overrides: dict[str, Any] = {}  # merged over the default claims

    def id_token(self, issuer: str = ISSUER) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": issuer,
            "aud": CLIENT_ID,
            "sub": USER,
            "uid": "00uPATEL",
            "email": USER,
            "name": "Amit Patel",
            "iat": now,
            "exp": now + 600,
            "groups": ["customer"],
            "amr": ["pwd", "email"],  # password and the emailed code
        }
        claims.update(self.claim_overrides)
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "k1"})

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/v1/token")
        self.token_requests.append({k: v[0] for k, v in parse_qs(request.content.decode()).items()})
        if self.mode == "reject":
            return httpx.Response(400, json={"error": "invalid_grant"})
        issuer = "https://evil.example.test" if self.mode == "bad_issuer" else ISSUER
        return httpx.Response(
            200,
            json={
                "access_token": "okta-access-token",
                "id_token": self.id_token(issuer),
                "refresh_token": "okta-refresh-token",
                "expires_in": 3600,
                "token_type": "Bearer",
            },
        )


def _settings() -> Settings:
    return Settings(
        issuer=ISSUER,
        client_id=CLIENT_ID,
        client_secret="client-secret",
        redirect_uri=f"{WEB_ORIGIN}/auth/callback",
        web_origin=WEB_ORIGIN,
        cookie_secure=False,
        session_idle_seconds=1800,
        session_absolute_seconds=28800,
        token_url=f"{ISSUER}/v1/token",
        jwks_url=f"{ISSUER}/v1/keys",
        cookie_name=COOKIE,
    )


@pytest.fixture(autouse=True)
def _reset_rate_limits() -> None:
    limiter.reset()


@pytest.fixture
def okta(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeOkta]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": "k1", "alg": "RS256", "use": "sig"})
    monkeypatch.setattr(PyJWKClient, "fetch_data", lambda _self: {"keys": [jwk]})
    jwks_clients.clear()
    yield FakeOkta(key)
    jwks_clients.clear()


def _make_client(
    okta: FakeOkta, enumeration_mode: EnumerationMode = EnumerationMode.EXPLICIT
) -> tuple[TestClient, InMemorySessionStore]:
    app = create_app()
    store = InMemorySessionStore()
    install_session_login(
        app,
        default_cookie_name=COOKIE,
        required=False,
        settings=_settings(),
        store=store,
        http_client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(okta.handler)),
    )
    install_signin(
        app,
        config=SigninConfig(
            transport="okta_js",
            enumeration_mode=enumeration_mode,
            staff_email_domains=frozenset({"mckesson.example"}),
            staff_signin_url=STAFF_URL,
        ),
        gateway=OktaIdxGateway(),
    )
    return TestClient(app, follow_redirects=False), store


@pytest.fixture
def client(okta: FakeOkta) -> TestClient:
    return _make_client(okta)[0]


def start(client: TestClient, email: str = USER) -> dict[str, Any]:
    resp = client.post("/auth/signin/okta/start", json={"email": email}, headers=ORIGIN)
    assert resp.status_code == 200, resp.text
    return resp.json()


def complete(
    client: TestClient,
    state: str,
    code: str = INTERACTION_CODE,
    verifier: str = VERIFIER,
) -> httpx.Response:
    return client.post(
        "/auth/signin/okta/complete",
        json={"state": state, "interactionCode": code, "codeVerifier": verifier},
        headers=ORIGIN,
    )


def test_start_staff_email_returns_staff_redirect(client: TestClient) -> None:
    body = start(client, STAFF)

    assert body["step"] == "staff"
    target = urlsplit(body["redirectTo"])
    assert f"{target.scheme}://{target.netloc}{target.path}" == STAFF_URL
    assert parse_qs(target.query) == {"login_hint": [STAFF]}
    assert "state" not in body
    assert TXN_COOKIE not in client.cookies  # no attempt for staff


def test_start_customer_sets_txn_cookie_and_returns_state(client: TestClient) -> None:
    body = start(client)

    assert body["step"] == "idx"
    assert len(body["state"]) >= 32
    assert "redirectTo" not in body
    assert client.cookies.get(TXN_COOKIE)
    set_cookie = client.post(
        "/auth/signin/okta/start", json={"email": USER}, headers=ORIGIN
    ).headers["set-cookie"]
    assert "HttpOnly" in set_cookie
    assert body["state"] != start(client)["state"]  # fresh per attempt


def _account_lookup(monkeypatch: pytest.MonkeyPatch, answer: bool | None) -> list[str]:
    from app.data import onboard_users

    asked: list[str] = []

    async def lookup(email: str) -> bool | None:
        asked.append(email)
        return answer

    monkeypatch.setattr(onboard_users, "has_active_account", lookup)
    return asked


def test_start_without_active_account_returns_not_found(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    asked = _account_lookup(monkeypatch, False)
    caplog.set_level("DEBUG")

    body = start(client, "Nobody@Clinic.Example")

    assert body == {"step": "not_found"}
    assert asked == ["nobody@clinic.example"]
    assert TXN_COOKIE not in client.cookies  # no attempt to continue
    assert "nobody@clinic.example" not in caplog.text.lower()


def test_start_shares_one_database_lookup_between_its_two_questions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data import onboard_users

    shared: list[bool] = []
    monkeypatch.setattr(onboard_users, "share_lookup", lambda: shared.append(True))
    _account_lookup(monkeypatch, True)

    start(client, "someone@clinic.example")

    assert shared == [True]


def test_start_with_active_account_returns_state(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _account_lookup(monkeypatch, True)

    assert start(client)["step"] == "idx"
    assert asked == [USER]


def test_start_goes_on_when_the_lookup_cannot_tell(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _account_lookup(monkeypatch, None)  # no database, or a database error

    assert start(client)["step"] == "idx"


def test_start_staff_email_skips_the_lookup(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _account_lookup(monkeypatch, False)

    assert start(client, STAFF)["step"] == "staff"
    assert asked == []


def test_start_generic_mode_never_reveals_missing_account(
    okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _account_lookup(monkeypatch, False)
    client = _make_client(okta, EnumerationMode.GENERIC)[0]

    assert start(client)["step"] == "idx"
    assert asked == []


def test_start_cross_origin_is_rejected(client: TestClient) -> None:
    resp = client.post(
        "/auth/signin/okta/start", json={"email": USER}, headers={"origin": "http://evil.test"}
    )
    assert resp.status_code == 403
    assert TXN_COOKIE not in client.cookies


def test_complete_cross_origin_is_rejected(client: TestClient, okta: FakeOkta) -> None:
    state = start(client)["state"]
    resp = client.post(
        "/auth/signin/okta/complete",
        json={"state": state, "interactionCode": INTERACTION_CODE, "codeVerifier": VERIFIER},
        headers={"origin": "http://evil.test"},
    )
    assert resp.status_code == 403
    assert okta.token_requests == []


def test_complete_without_txn_cookie_creates_no_session(client: TestClient, okta: FakeOkta) -> None:
    state = start(client)["state"]
    client.cookies.clear()

    resp = complete(client, state)

    assert resp.status_code == 200
    assert resp.json()["step"] == "failed"
    assert resp.json()["reference"].startswith("MCK-AUTH-")
    assert COOKIE not in client.cookies
    assert okta.token_requests == []  # Okta is not even called


def test_complete_with_expired_attempt_returns_failed_and_clears_cookie(
    okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.signin import transactions

    client, _store = _make_client(okta)
    state = start(client)["state"]
    assert client.cookies.get(TXN_COOKIE)
    real_now = transactions.now()
    monkeypatch.setattr(transactions, "now", lambda: real_now + 10_000)

    resp = complete(client, state)

    body = resp.json()
    assert body["step"] == "failed"
    assert body["reference"].startswith("MCK-AUTH-")
    assert TXN_COOKIE not in client.cookies  # the stale cookie is cleared
    assert COOKIE not in client.cookies
    assert okta.token_requests == []


def test_complete_with_wrong_state_creates_no_session(client: TestClient, okta: FakeOkta) -> None:
    start(client)

    resp = complete(client, "not-the-state")

    assert resp.json()["step"] == "email"
    assert COOKIE not in client.cookies
    assert okta.token_requests == []
    # The attempt is over: even the right state no longer works.
    assert client.get("/auth/signin/state").json() == {"step": "email"}


def test_complete_success_sets_session_cookie_and_returns_done(
    client: TestClient, okta: FakeOkta
) -> None:
    state = start(client)["state"]

    resp = complete(client, state)

    assert resp.status_code == 200
    assert resp.json() == {"step": "done", "redirectTo": "/"}
    assert client.cookies.get(COOKIE)
    assert TXN_COOKIE not in client.cookies
    assert okta.token_requests == [
        {
            "client_id": CLIENT_ID,
            "client_secret": "client-secret",
            "grant_type": "interaction_code",
            "interaction_code": INTERACTION_CODE,
            "code_verifier": VERIFIER,
        }
    ]
    me = client.get("/auth/me").json()
    assert me["email"] == USER
    assert me["sub"] == USER
    assert me["groups"] == ["customer"]


def test_complete_replaces_existing_session_id(okta: FakeOkta) -> None:
    client, store = _make_client(okta)
    state = start(client)["state"]
    t = time.time()
    planted = store.create(
        Session(
            sub="someone-else",
            email="x@example.com",
            groups=[],
            access_token="a",
            refresh_token=None,
            access_expires_at=t + 3600,
            created_at=t,
            last_seen_at=t,
        )
    )
    client.cookies.set(COOKIE, planted, domain="testserver.local", path="/")

    resp = complete(client, state)

    assert resp.json()["step"] == "done"
    new_id = client.cookies.get(COOKIE)
    assert new_id and new_id != planted
    assert store.get(new_id) is not None
    assert store.get(planted) is None  # the old id is dead, not adopted


def test_complete_twice_mints_one_session(client: TestClient, okta: FakeOkta) -> None:
    state = start(client)["state"]
    txn_cookie = client.cookies.get(TXN_COOKIE)

    first = complete(client, state)
    assert first.json()["step"] == "done"
    # Replay the same request, with the old transaction cookie.
    client.cookies.clear()
    client.cookies.set(TXN_COOKIE, txn_cookie, path="/auth")
    second = complete(client, state)

    assert second.json()["step"] == "failed"  # the attempt is gone
    assert COOKIE not in client.cookies
    assert len(okta.token_requests) == 1


def test_complete_with_rejected_code_returns_failed(client: TestClient, okta: FakeOkta) -> None:
    okta.mode = "reject"
    state = start(client)["state"]

    resp = complete(client, state)

    body = resp.json()
    assert resp.status_code == 200
    assert body["step"] == "failed"
    assert body["reference"].startswith("MCK-AUTH-")
    assert COOKIE not in client.cookies
    assert TXN_COOKIE not in client.cookies


def test_complete_with_bad_issuer_id_token_returns_failed(
    client: TestClient, okta: FakeOkta
) -> None:
    okta.mode = "bad_issuer"
    state = start(client)["state"]

    resp = complete(client, state)

    assert resp.json()["step"] == "failed"
    assert resp.json()["reference"].startswith("MCK-AUTH-")
    assert COOKIE not in client.cookies


def test_complete_with_other_users_token_is_rejected(
    client: TestClient, okta: FakeOkta, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    okta.claim_overrides = {"email": "someone.else@other.example", "sub": "someone.else"}
    state = start(client)["state"]

    resp = complete(client, state)

    body = resp.json()
    assert body["step"] == "failed"
    assert body["reference"].startswith("MCK-AUTH-")
    assert COOKIE not in client.cookies
    assert TXN_COOKIE not in client.cookies
    assert "identity_mismatch" in caplog.text
    assert "someone.else" not in caplog.text
    assert USER not in caplog.text


def test_complete_with_staff_token_email_is_rejected(
    client: TestClient, okta: FakeOkta, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    # The attempt started for a customer address, but the token is a staff identity.
    okta.claim_overrides = {"email": STAFF}
    state = start(client)["state"]

    resp = complete(client, state)

    assert resp.json()["step"] == "failed"
    assert COOKIE not in client.cookies
    # Staff domain is checked with its own stage only when the addresses match; here
    # the attempt email differs, so the mismatch fires first.
    assert "identity_mismatch" in caplog.text


def test_complete_with_staff_domain_attempt_and_token_is_rejected(
    okta: FakeOkta, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Attempt and token agree, but the address is on a staff domain (config changed
    # between /start and /complete): never sign it in here.
    from app.signin import okta_js_router

    caplog.set_level("DEBUG")
    client, _store = _make_client(okta)
    state = start(client)["state"]
    monkeypatch.setattr(SigninConfig, "is_staff_email", lambda _self, email: email == USER)

    resp = complete(client, state)

    assert resp.json()["step"] == "failed"
    assert "staff_identity" in caplog.text
    assert COOKIE not in client.cookies
    assert okta_js_router  # imported to make the module under test explicit


def test_complete_matches_token_email_case_insensitively(
    client: TestClient, okta: FakeOkta
) -> None:
    okta.claim_overrides = {"email": USER.upper()}
    state = start(client)["state"]

    assert complete(client, state).json()["step"] == "done"
    assert client.cookies.get(COOKIE)


@pytest.mark.parametrize("override", [{"sub": ""}, {"email": ""}])
def test_complete_rejects_empty_sub_or_email(
    client: TestClient, okta: FakeOkta, override: dict[str, str]
) -> None:
    okta.claim_overrides = override
    state = start(client)["state"]

    resp = complete(client, state)

    assert resp.json()["step"] == "failed"
    assert COOKIE not in client.cookies


@pytest.mark.parametrize(
    ("claims", "expected"),
    [({}, "00uPATEL"), ({"uid": None}, USER), ({"uid": ""}, USER)],
)
def test_idp_user_id_is_uid_else_sub(
    client: TestClient,
    okta: FakeOkta,
    monkeypatch: pytest.MonkeyPatch,
    claims: dict[str, Any],
    expected: str,
) -> None:
    from app.signin import okta_js_router

    seen: list[Any] = []

    async def capture(*args: Any) -> None:
        seen.append(args[6])  # the SignedInIdentity

    monkeypatch.setattr(okta_js_router, "finish_signin", capture)
    okta.claim_overrides = claims
    state = start(client)["state"]

    assert complete(client, state).json()["step"] == "done"
    assert seen[0].idp_user_id == expected


def test_state_after_start_reports_email_step(client: TestClient) -> None:
    start(client)

    assert client.get("/auth/signin/state").json() == {"step": "email"}


def test_logs_never_contain_code_verifier_or_interaction_code(
    client: TestClient, okta: FakeOkta, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    state = start(client)["state"]
    assert complete(client, state).json()["step"] == "done"
    okta.mode = "reject"
    state = start(client)["state"]
    assert complete(client, state).json()["step"] == "failed"

    out = caplog.text
    assert "okta_idx_started" in out
    assert "okta_idx_completed" in out
    assert "okta_idx_failed" in out
    for secret in (INTERACTION_CODE, VERIFIER, "VERIFIER-SECRET", state, USER, "okta-access-token"):
        assert secret not in out


def _unreachable(_request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("okta is unreachable")


def test_staff_signin_unchanged_when_transport_is_okta_js(
    okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Okta down: the token endpoint and the key set both fail.
    def _jwks_down(_self: PyJWKClient) -> dict[str, Any]:
        raise httpx.ConnectError("okta is unreachable")

    monkeypatch.setattr(PyJWKClient, "fetch_data", _jwks_down)
    okta.handler = _unreachable  # type: ignore[method-assign]
    client, _store = _make_client(okta)

    for path in ("/auth/signin/identify", "/auth/signin/okta/start"):
        resp = client.post(path, json={"email": STAFF.upper()}, headers=ORIGIN)

        assert resp.status_code == 200, (path, resp.text)
        body = resp.json()
        assert body["step"] == "staff", path
        target = urlsplit(body["redirectTo"])
        assert f"{target.scheme}://{target.netloc}{target.path}" == STAFF_URL
        assert parse_qs(target.query) == {"login_hint": [STAFF]}
        assert TXN_COOKIE not in client.cookies  # no attempt, no session
        assert COOKIE not in client.cookies


def test_gateway_transport_still_default(okta: FakeOkta, monkeypatch: pytest.MonkeyPatch) -> None:
    from testing.scripted_gateway import ScriptedGateway

    monkeypatch.delenv("SIGNIN_TRANSPORT", raising=False)
    assert SigninConfig().transport == "gateway"

    app = create_app()
    store = InMemorySessionStore()
    install_session_login(
        app,
        default_cookie_name=COOKIE,
        required=False,
        settings=_settings(),
        store=store,
    )
    install_signin(
        app,
        config=SigninConfig(
            staff_email_domains=frozenset({"mckesson.example"}), staff_signin_url=STAFF_URL
        ),
        gateway=ScriptedGateway(password="Test-only-pass-1", code="135790", lockout_threshold=3),
    )
    client = TestClient(app, follow_redirects=False)

    # The okta_js routes are not mounted at all.
    for path in ("/auth/signin/okta/start", "/auth/signin/okta/complete"):
        assert client.post(path, json={}, headers=ORIGIN).status_code == 404, path
    # Staff handoff is the same as ever.
    staff = client.post("/auth/signin/identify", json={"email": STAFF}, headers=ORIGIN).json()
    assert staff["step"] == "staff"
    # The gateway-driven mock flow still signs a customer in.
    step = client.post("/auth/signin/identify", json={"email": USER}, headers=ORIGIN).json()
    assert step["step"] == "password"
    step = client.post(
        "/auth/signin/password", json={"password": "Test-only-pass-1"}, headers=ORIGIN
    ).json()
    assert step["step"] == "code"
    step = client.post("/auth/signin/code", json={"code": "135790"}, headers=ORIGIN).json()
    assert step["step"] == "done"
    assert client.cookies.get(COOKIE)
    assert client.get("/auth/me").json()["email"] == USER


def _app_with_settings(dpop: bool) -> Any:
    from dataclasses import replace

    app = create_app()
    install_session_login(
        app,
        default_cookie_name=COOKIE,
        required=False,
        settings=replace(_settings(), dpop_enabled=dpop),
        store=InMemorySessionStore(),
    )
    return app


def test_okta_js_with_dpop_refuses_to_boot() -> None:
    app = _app_with_settings(dpop=True)
    with pytest.raises(ConfigError, match="DPOP"):
        install_signin(app, config=SigninConfig(transport="okta_js"), gateway=OktaIdxGateway())


def test_okta_js_with_dpop_from_env_refuses_to_boot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OKTA_DPOP_ENABLED", "true")
    monkeypatch.setenv("SIGNIN_TRANSPORT", "okta_js")
    with pytest.raises(ConfigError, match="DPOP"):
        install_signin(create_app())


def test_okta_js_without_dpop_boots() -> None:
    install_signin(
        _app_with_settings(dpop=False),
        config=SigninConfig(transport="okta_js"),
        gateway=OktaIdxGateway(),
    )


def test_gateway_transport_with_dpop_is_unaffected() -> None:
    from testing.scripted_gateway import ScriptedGateway

    app = _app_with_settings(dpop=True)
    install_signin(
        app,
        config=SigninConfig(),
        gateway=ScriptedGateway(password="Test-only-pass-1", code="135790"),
    )  # does not raise


def test_load_signin_config_rejects_invalid_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.signin.config import load_signin_config

    monkeypatch.setenv("SIGNIN_TRANSPORT", "bogus")
    with pytest.raises(ConfigError, match="SIGNIN_TRANSPORT"):
        load_signin_config()
    monkeypatch.setenv("SIGNIN_TRANSPORT", "okta_js")
    assert load_signin_config().transport == "okta_js"
    monkeypatch.delenv("SIGNIN_TRANSPORT")
    assert load_signin_config().transport == "gateway"


def test_explicit_config_selects_matching_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    # Env says gateway, explicit config says okta_js: the gateway follows the config.
    monkeypatch.delenv("SIGNIN_TRANSPORT", raising=False)
    monkeypatch.delenv("SIGNIN_GATEWAY", raising=False)
    app = _app_with_settings(dpop=False)
    install_signin(app, config=SigninConfig(transport="okta_js"))
    assert isinstance(app.state.signin.gateway, OktaIdxGateway)


# --- activation attempt: an invitee opens an email link, no email is known at start ---

ACTIVATION_START = "/auth/signin/okta/activation/start"


def activation_start(client: TestClient) -> dict[str, Any]:
    resp = client.post(ACTIVATION_START, json={}, headers=ORIGIN)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_activation_start_sets_attempt_cookie_and_returns_state(client: TestClient) -> None:
    resp = client.post(ACTIVATION_START, json={}, headers=ORIGIN)

    body = resp.json()
    assert resp.status_code == 200
    assert body["step"] == "idx"
    assert len(body["state"]) >= 32
    assert "redirectTo" not in body
    assert client.cookies.get(TXN_COOKIE)
    assert "HttpOnly" in resp.headers["set-cookie"]
    assert body["state"] != activation_start(client)["state"]  # fresh per attempt


def test_activation_start_cross_origin_is_rejected(client: TestClient) -> None:
    resp = client.post(ACTIVATION_START, json={}, headers={"origin": "http://evil.test"})

    assert resp.status_code == 403
    assert TXN_COOKIE not in client.cookies


def test_activation_complete_signs_in_and_returns_account_ready(
    client: TestClient, okta: FakeOkta
) -> None:
    state = activation_start(client)["state"]

    resp = complete(client, state)

    assert resp.status_code == 200
    assert resp.json() == {"step": "account_ready", "redirectTo": "/"}
    assert client.cookies.get(COOKIE)
    assert TXN_COOKIE not in client.cookies
    assert len(okta.token_requests) == 1
    assert client.get("/auth/me").json()["email"] == USER


def test_activation_complete_signs_in_with_activation_method(
    client: TestClient, okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.signin import okta_js_router

    seen: list[Any] = []

    async def capture(*args: Any) -> None:
        seen.append(args[7])  # the sign-in method

    monkeypatch.setattr(okta_js_router, "finish_signin", capture)
    state = activation_start(client)["state"]

    assert complete(client, state).json()["step"] == "account_ready"
    assert seen == ["okta_idx_activation"]


def test_activation_complete_activates_the_user_before_the_session(
    client: TestClient, okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data import onboard_users
    from app.signin import okta_js_router

    order: list[str] = []
    asked: list[dict[str, str]] = []

    async def activate(**kwargs: str) -> bool:
        order.append("activate")
        asked.append(kwargs)
        return True

    async def finish(*_args: Any) -> None:
        order.append("session")

    monkeypatch.setattr(onboard_users, "activate_on_signup", activate)
    monkeypatch.setattr(okta_js_router, "finish_signin", finish)
    state = activation_start(client)["state"]

    assert complete(client, state).json()["step"] == "account_ready"
    # The Okta id and email come from the verified ID token, never from the request.
    assert asked == [{"okta_user_id": "00uPATEL", "email": USER}]
    assert order == ["activate", "session"]


def test_a_normal_signin_never_activates_anyone(
    client: TestClient, okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data import onboard_users

    async def activate(**_kwargs: str) -> bool:
        raise AssertionError("a sign-in must not activate (ADR-0006)")

    monkeypatch.setattr(onboard_users, "activate_on_signup", activate)
    state = start(client)["state"]

    assert complete(client, state).json()["step"] == "done"


def test_activation_complete_database_error_returns_failed_with_reference_and_no_session(
    client: TestClient,
    okta: FakeOkta,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.data import onboard_users
    from sqlalchemy.exc import OperationalError

    async def broken(**_kwargs: str) -> bool:
        raise OperationalError("UPDATE", {}, Exception("db down"))

    monkeypatch.setattr(onboard_users, "activate_on_signup", broken)
    caplog.set_level("DEBUG")
    state = activation_start(client)["state"]

    body = complete(client, state).json()

    assert body["step"] == "failed"
    assert body["reference"].startswith("MCK-AUTH-")
    assert COOKIE not in client.cookies
    assert TXN_COOKIE not in client.cookies
    assert "activation_failed" in caplog.text
    assert USER not in caplog.text


def test_activation_complete_rejects_staff_domain_token_email(
    client: TestClient, okta: FakeOkta, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    okta.claim_overrides = {"email": STAFF}
    state = activation_start(client)["state"]

    resp = complete(client, state)

    assert resp.json()["step"] == "failed"
    assert resp.json()["reference"].startswith("MCK-AUTH-")
    assert COOKIE not in client.cookies
    assert TXN_COOKIE not in client.cookies
    assert "staff_identity" in caplog.text
    assert STAFF not in caplog.text


@pytest.mark.parametrize("override", [{"email": ""}, {"sub": ""}])
def test_activation_complete_rejects_empty_email(
    client: TestClient, okta: FakeOkta, override: dict[str, str]
) -> None:
    okta.claim_overrides = override
    state = activation_start(client)["state"]

    resp = complete(client, state)

    assert resp.json()["step"] == "failed"
    assert COOKIE not in client.cookies
    assert TXN_COOKIE not in client.cookies


def test_activation_complete_twice_mints_one_session(client: TestClient, okta: FakeOkta) -> None:
    state = activation_start(client)["state"]
    txn_cookie = client.cookies.get(TXN_COOKIE)

    first = complete(client, state)
    assert first.json()["step"] == "account_ready"
    client.cookies.clear()
    client.cookies.set(TXN_COOKIE, txn_cookie, path="/auth")
    second = complete(client, state)

    assert second.json()["step"] == "failed"
    assert COOKIE not in client.cookies
    assert len(okta.token_requests) == 1


def test_activation_complete_without_attempt_returns_failed_with_reference(
    client: TestClient, okta: FakeOkta
) -> None:
    state = activation_start(client)["state"]
    client.cookies.clear()

    resp = complete(client, state)

    assert resp.json()["step"] == "failed"
    assert resp.json()["reference"].startswith("MCK-AUTH-")
    assert COOKIE not in client.cookies
    assert okta.token_requests == []


def test_activation_complete_with_wrong_state_creates_no_session(
    client: TestClient, okta: FakeOkta
) -> None:
    activation_start(client)

    resp = complete(client, "not-the-state")

    assert resp.json()["step"] == "email"
    assert COOKIE not in client.cookies
    assert okta.token_requests == []
    assert client.get("/auth/signin/state").json() == {"step": "email"}


def test_activation_attempt_reports_email_step_on_state(client: TestClient) -> None:
    activation_start(client)

    assert client.get("/auth/signin/state").json() == {"step": "email"}


def test_activation_logs_never_contain_code_verifier_or_state(
    client: TestClient, okta: FakeOkta, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    state = activation_start(client)["state"]
    assert complete(client, state).json()["step"] == "account_ready"
    okta.mode = "reject"
    state2 = activation_start(client)["state"]
    assert complete(client, state2).json()["step"] == "failed"

    out = caplog.text
    assert "okta_idx_activation_started" in out
    assert "okta_idx_completed" in out
    assert "okta_idx_failed" in out
    for secret in (
        INTERACTION_CODE,
        VERIFIER,
        "VERIFIER-SECRET",
        state,
        state2,
        USER,
        "okta-access-token",
    ):
        assert secret not in out


# --- the session backend refuses the signed-in user (e.g. session-core, still `invited`) ---


def _refuse_logins(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from auth_core.session_login import LoginRefused

    async def refuse(*_args: Any, **_kwargs: Any) -> str:
        raise LoginRefused("not_active")

    backend = client.app.state.session_login.backend  # type: ignore[attr-defined]
    monkeypatch.setattr(backend, "login", refuse)


@pytest.mark.parametrize("kind", ["signin", "activation"])
def test_complete_login_refused_returns_failed_with_reference_and_no_session(
    client: TestClient,
    okta: FakeOkta,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    kind: str,
) -> None:
    caplog.set_level("DEBUG")
    _refuse_logins(client, monkeypatch)
    state = (start(client) if kind == "signin" else activation_start(client))["state"]

    resp = complete(client, state)

    assert resp.status_code == 200
    body = resp.json()
    assert body["step"] == "failed"
    assert body["reference"].startswith("MCK-AUTH-")
    assert COOKIE not in client.cookies
    assert TXN_COOKIE not in client.cookies
    failures = [r for r in caplog.records if "okta_idx_failed" in r.getMessage()]
    assert len(failures) == 1
    assert "not_active" in failures[0].getMessage()
    assert body["reference"] in failures[0].getMessage()
    for secret in (USER, "okta-access-token", "okta-refresh-token", state):
        assert secret not in caplog.text


# --- activation attempts live longer than sign-in attempts ---


def _client_with_ttls(okta: FakeOkta, signin_ttl: int, activation_ttl: int) -> TestClient:
    app = create_app()
    install_session_login(
        app,
        default_cookie_name=COOKIE,
        required=False,
        settings=_settings(),
        store=InMemorySessionStore(),
        http_client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(okta.handler)),
    )
    install_signin(
        app,
        config=SigninConfig(
            transport="okta_js",
            transaction_ttl_seconds=signin_ttl,
            activation_ttl_seconds=activation_ttl,
        ),
        gateway=OktaIdxGateway(),
    )
    return TestClient(app, follow_redirects=False)


def _advance(monkeypatch: pytest.MonkeyPatch, seconds: int) -> None:
    from app.signin import transactions

    real_now = transactions.now()
    monkeypatch.setattr(transactions, "now", lambda: real_now + seconds)


def test_activation_attempt_outlives_the_signin_ttl(
    okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client_with_ttls(okta, signin_ttl=600, activation_ttl=1800)
    resp = client.post(ACTIVATION_START, json={}, headers=ORIGIN)
    assert "Max-Age=1800" in resp.headers["set-cookie"]
    _advance(monkeypatch, 1200)

    assert complete(client, resp.json()["state"]).json()["step"] == "account_ready"


def test_activation_attempt_expires_after_its_own_ttl(
    okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client_with_ttls(okta, signin_ttl=600, activation_ttl=1800)
    state = activation_start(client)["state"]
    _advance(monkeypatch, 1801)

    body = complete(client, state).json()

    assert body["step"] == "failed"
    assert body["reference"].startswith("MCK-AUTH-")
    assert okta.token_requests == []


def test_signin_attempt_keeps_the_signin_ttl(
    okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client_with_ttls(okta, signin_ttl=600, activation_ttl=1800)
    resp = client.post("/auth/signin/okta/start", json={"email": USER}, headers=ORIGIN)
    assert "Max-Age=600" in resp.headers["set-cookie"]
    _advance(monkeypatch, 601)

    assert complete(client, resp.json()["state"]).json()["step"] == "failed"
    assert okta.token_requests == []


def test_load_signin_config_reads_activation_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.signin.config import load_signin_config

    monkeypatch.delenv("SIGNIN_ACTIVATION_TTL_SECONDS", raising=False)
    assert load_signin_config().activation_ttl_seconds == 1800
    monkeypatch.setenv("SIGNIN_ACTIVATION_TTL_SECONDS", "3600")
    assert load_signin_config().activation_ttl_seconds == 3600


@pytest.mark.parametrize("raw", ["0", "59", "-5", "soon"])
def test_load_signin_config_rejects_invalid_activation_ttl(
    monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    from app.signin.config import load_signin_config

    monkeypatch.setenv("SIGNIN_ACTIVATION_TTL_SECONDS", raw)
    with pytest.raises(ConfigError, match="SIGNIN_ACTIVATION_TTL_SECONDS"):
        load_signin_config()


# --- activation start: dormant under the gateway transport, rate limited under okta_js ---


def test_activation_start_is_404_under_gateway_transport(okta: FakeOkta) -> None:
    from testing.scripted_gateway import ScriptedGateway

    app = create_app()
    install_session_login(
        app,
        default_cookie_name=COOKIE,
        required=False,
        settings=_settings(),
        store=InMemorySessionStore(),
    )
    install_signin(
        app,
        config=SigninConfig(),
        gateway=ScriptedGateway(password="Test-only-pass-1", code="135790"),
    )
    client = TestClient(app, follow_redirects=False)

    assert client.post(ACTIVATION_START, json={}, headers=ORIGIN).status_code == 404
    assert TXN_COOKIE not in client.cookies


def test_activation_start_is_rate_limited_to_10_per_minute(client: TestClient) -> None:
    statuses = [
        client.post(ACTIVATION_START, json={}, headers=ORIGIN).status_code for _ in range(11)
    ]

    assert statuses[:10] == [200] * 10
    assert statuses[10] == 429


# --- Staff or customer comes from the database; the domain list is only the fallback -------------

PARTNER = "partner@mckesson.example"  # on the staff domain, but a customer contact
CONTRACTOR = "contractor@other.example"  # staff, but not on the staff domain


def _kind(monkeypatch: pytest.MonkeyPatch, answer: str | None) -> None:
    from app.data import onboard_users

    async def user_kind(email: str) -> str | None:
        return answer

    async def has_active_account(email: str) -> bool | None:
        return True

    monkeypatch.setattr(onboard_users, "user_kind", user_kind)
    monkeypatch.setattr(onboard_users, "has_active_account", has_active_account)


def test_start_staff_domain_address_of_a_customer_goes_the_customer_way(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _kind(monkeypatch, "external")

    body = start(client, PARTNER)

    assert body["step"] == "idx"
    assert body["state"]


def test_start_staff_address_on_another_domain_goes_to_the_staff_app(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _kind(monkeypatch, "internal")

    body = start(client, CONTRACTOR)

    assert body["step"] == "staff"
    assert parse_qs(urlsplit(body["redirectTo"]).query) == {"login_hint": [CONTRACTOR]}
    assert TXN_COOKIE not in client.cookies


def test_complete_staff_domain_address_of_a_customer_signs_in(
    client: TestClient, okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    _kind(monkeypatch, "external")
    okta.claim_overrides = {"email": PARTNER}
    state = start(client, PARTNER)["state"]

    resp = complete(client, state)

    assert resp.json() == {"step": "done", "redirectTo": "/"}
    assert client.cookies.get(COOKIE)


def test_complete_with_an_identity_the_database_says_is_staff_is_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    state = start(client)["state"]  # started as a customer: the database knew nothing yet
    _kind(monkeypatch, "internal")  # ... and now says this address is staff

    resp = complete(client, state)

    assert resp.json()["step"] == "failed"
    assert "staff_identity" in caplog.text
    assert COOKIE not in client.cookies


def test_complete_refuses_when_the_database_cannot_say_who_this_is(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    state = start(client)["state"]
    _kind(monkeypatch, "unknown")  # a database error or timeout at the one step that rejects staff

    resp = complete(client, state)

    assert resp.json()["step"] == "failed"
    # refused like staff, but the log says the lookup failed: an outage is not a staff identity
    assert "audience_lookup_failed" in caplog.text
    assert "staff_identity" not in caplog.text
    assert COOKIE not in client.cookies
