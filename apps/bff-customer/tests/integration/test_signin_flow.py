"""Customer sign-in screens API: email -> password -> email code, in that order.

Runs against the mock identity gateway (no Okta, no email). Covers the order
rules, both enumeration modes, lockout, code attempts, resend cooldown, CSRF,
the failure reference, and that passwords and codes never leak.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx
import pytest
from app.limiter import limiter
from app.main import create_app
from app.signin import install_signin
from app.signin.config import EnumerationMode, SigninConfig
from app.signin.gateway import GatewayError, OtpResult, OtpStatus
from app.signin.mock_gateway import MockGateway
from app.signin.okta_idx_gateway import OktaIdxGateway
from app.signin.router import SigninState
from app.signin.transactions import InMemoryTransactionStore
from auth_core.session_login import (
    ConfigError,
    InMemorySessionStore,
    Settings,
    install_session_login,
)
from fastapi.testclient import TestClient

WEB_ORIGIN = "http://localhost:5173"
COOKIE = "bff_customer_session"
TXN_COOKIE = f"{COOKIE}_signin"
ORIGIN = {"origin": WEB_ORIGIN}

PASSWORD = "Test-only-pass-1"
CODE = "135790"
USER = "amit.patel@patelophthalmology.example"
LOCKED_USER = "locked.user@example.com"


def _mock_settings() -> Settings:
    return Settings(
        issuer="",
        client_id="",
        client_secret="",
        redirect_uri="",
        web_origin=WEB_ORIGIN,
        cookie_secure=False,
        session_idle_seconds=1800,
        session_absolute_seconds=28800,
        cookie_name=COOKIE,
        gateway="mock",
    )


def _make_client(
    config: SigninConfig | None = None,
    gateway: object | None = None,
) -> tuple[TestClient, InMemorySessionStore]:
    cfg = config or SigninConfig()
    app = create_app()
    store = InMemorySessionStore()
    install_session_login(
        app, default_cookie_name=COOKIE, required=False, settings=_mock_settings(), store=store
    )
    app.state.signin = SigninState(
        config=cfg,
        gateway=gateway or MockGateway(password=PASSWORD, code=CODE, lockout_threshold=3),  # type: ignore[arg-type]
        transactions=InMemoryTransactionStore(cfg.transaction_ttl_seconds),
    )
    return TestClient(app, follow_redirects=False), store


@pytest.fixture(autouse=True)
def _reset_rate_limits() -> None:
    limiter.reset()


@pytest.fixture
def client() -> TestClient:
    return _make_client()[0]


def identify(client: TestClient, email: str = USER) -> dict[str, object]:
    resp = client.post("/auth/signin/identify", json={"email": email}, headers=ORIGIN)
    assert resp.status_code == 200, resp.text
    return resp.json()


def password(client: TestClient, value: str = PASSWORD) -> dict[str, object]:
    resp = client.post("/auth/signin/password", json={"password": value}, headers=ORIGIN)
    assert resp.status_code == 200, resp.text
    return resp.json()


def code(client: TestClient, value: str = CODE) -> dict[str, object]:
    resp = client.post("/auth/signin/code", json={"code": value}, headers=ORIGIN)
    assert resp.status_code == 200, resp.text
    return resp.json()


# --- the happy path ---------------------------------------------------------


def test_email_then_password_then_code_signs_in() -> None:
    client, store = _make_client()

    assert identify(client) == {
        "step": "password",
        "maskedEmail": "a••••••@patelophthalmology.example",
        "hasPasskey": False,
    }
    assert client.cookies.get(TXN_COOKIE)

    after_password = password(client)
    assert after_password["step"] == "code"
    assert after_password["maxAttempts"] == 3
    assert COOKIE not in client.cookies  # not signed in until the code is checked

    done = code(client)
    assert done == {"step": "done", "redirectTo": "/"}
    assert client.cookies.get(COOKIE)
    assert TXN_COOKIE not in client.cookies  # the attempt is gone

    me = client.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == USER
    assert me.json()["sub"] == "user-amit.patel"


def test_state_reports_the_current_step_for_a_refresh(client: TestClient) -> None:
    assert client.get("/auth/signin/state").json() == {"step": "email"}
    identify(client)
    assert client.get("/auth/signin/state").json()["step"] == "password"
    password(client)
    assert client.get("/auth/signin/state").json()["step"] == "code"


# --- the order is enforced server-side ---------------------------------------


def test_code_is_refused_before_the_password(client: TestClient) -> None:
    identify(client)
    result = code(client)
    assert result["step"] == "password"  # sent back to the password, no session
    assert COOKIE not in client.cookies


def test_code_without_any_attempt_goes_back_to_email(client: TestClient) -> None:
    assert code(client) == {"step": "email"}
    assert COOKIE not in client.cookies


def test_password_without_an_email_goes_back_to_email(client: TestClient) -> None:
    assert password(client) == {"step": "email"}


def test_a_wrong_password_never_reaches_the_code_step(client: TestClient) -> None:
    identify(client)
    assert password(client, "wrong")["error"] == "invalid_password"
    assert code(client)["step"] == "password"
    assert COOKIE not in client.cookies


def test_a_new_email_discards_the_previous_attempt(client: TestClient) -> None:
    identify(client)
    password(client)  # first attempt is now at the code step
    identify(client, "demo@example.com")
    assert client.get("/auth/signin/state").json()["step"] == "password"
    assert code(client)["step"] == "password"


def test_cancel_drops_the_attempt(client: TestClient) -> None:
    identify(client)
    assert client.post("/auth/signin/cancel", headers=ORIGIN).status_code == 204
    assert client.get("/auth/signin/state").json() == {"step": "email"}


# --- errors from the designs --------------------------------------------------


def test_wrong_password_keeps_the_password_step(client: TestClient) -> None:
    identify(client)
    result = password(client, "not-it")
    assert result["step"] == "password"
    assert result["error"] == "invalid_password"


def test_too_many_wrong_passwords_lock_the_account(client: TestClient) -> None:
    identify(client)
    password(client, "nope-1")
    password(client, "nope-2")
    assert password(client, "nope-3") == {"step": "locked"}
    # Locked now even with the right password, on a fresh attempt.
    assert identify(client) == {"step": "locked"}


def test_a_locked_account_is_reported_at_the_email_step(client: TestClient) -> None:
    assert identify(client, LOCKED_USER) == {"step": "locked"}
    assert TXN_COOKIE not in client.cookies


def test_unknown_email_shows_not_found_in_explicit_mode(client: TestClient) -> None:
    assert identify(client, "nobody@example.com") == {"step": "not_found"}
    assert TXN_COOKIE not in client.cookies


def _choose_password(client: TestClient) -> None:
    """Generic mode starts everyone on the password-or-passkey choice (3.3)."""
    resp = client.post("/auth/signin/method", json={"method": "password"}, headers=ORIGIN)
    assert resp.json()["step"] == "password"


def test_unknown_email_looks_like_a_wrong_password_in_generic_mode() -> None:
    client, _ = _make_client(SigninConfig(enumeration_mode=EnumerationMode.GENERIC))
    assert identify(client, "nobody@example.com")["step"] == "passkey"
    _choose_password(client)
    # Even the mock's real password fails: there is no account.
    assert password(client)["error"] == "invalid_password"
    assert code(client)["step"] == "password"


def test_generic_mode_never_reveals_a_locked_account() -> None:
    client, _ = _make_client(SigninConfig(enumeration_mode=EnumerationMode.GENERIC))
    assert identify(client, LOCKED_USER)["step"] == "passkey"
    _choose_password(client)
    # A lock looks exactly like a wrong password, so it cannot prove the account exists.
    assert password(client)["error"] == "invalid_password"


def test_wrong_codes_count_attempts_then_end_the_attempt(client: TestClient) -> None:
    identify(client)
    password(client)
    first = code(client, "000000")
    assert first["error"] == "invalid_code"
    assert (first["attempt"], first["maxAttempts"]) == (1, 3)
    assert code(client, "000001")["attempt"] == 2
    failed = code(client, "000002")
    assert failed["step"] == "failed"
    assert re.fullmatch(r"MCK-AUTH-\d{5}", str(failed["reference"]))
    # The attempt is over: the right code no longer works.
    assert code(client)["step"] == "email"
    assert COOKIE not in client.cookies


def test_resend_has_a_cooldown_and_does_not_reset_attempts(client: TestClient) -> None:
    identify(client)
    password(client)
    code(client, "000000")
    too_soon = client.post("/auth/signin/code/resend", headers=ORIGIN).json()
    assert too_soon["error"] == "resend_too_soon"
    assert too_soon["retryAfterSeconds"] > 0

    client2, _ = _make_client(SigninConfig(resend_cooldown_seconds=0))
    identify(client2)
    password(client2)
    code(client2, "000000")
    assert client2.post("/auth/signin/code/resend", headers=ORIGIN).json()["step"] == "code"
    assert code(client2, "000001")["attempt"] == 2  # still counting from before


def test_code_format_is_validated(client: TestClient) -> None:
    identify(client)
    password(client)
    resp = client.post("/auth/signin/code", json={"code": "12ab56"}, headers=ORIGIN)
    assert resp.status_code == 422


def test_provider_failure_shows_the_failure_screen_with_a_reference() -> None:
    client, _ = _make_client(gateway=OktaIdxGateway())  # placeholder: not built yet
    result = identify(client)
    assert result["step"] == "failed"
    assert re.fullmatch(r"MCK-AUTH-\d{5}", str(result["reference"]))


# --- security ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/auth/signin/identify", {"email": USER}),
        ("/auth/signin/password", {"password": PASSWORD}),
        ("/auth/signin/code", {"code": CODE}),
        ("/auth/signin/code/resend", None),
        ("/auth/signin/cancel", None),
    ],
)
def test_posts_need_a_same_origin_request(client: TestClient, path: str, body: object) -> None:
    assert client.post(path, json=body).status_code == 403
    assert (
        client.post(path, json=body, headers={"origin": "https://evil.example"}).status_code == 403
    )


def test_transaction_cookie_is_httponly_strict_and_scoped(client: TestClient) -> None:
    resp = client.post("/auth/signin/identify", json={"email": USER}, headers=ORIGIN)
    header = resp.headers["set-cookie"].lower()
    assert f"{TXN_COOKIE}=" in header
    assert "httponly" in header
    assert "samesite=strict" in header
    assert "path=/auth;" in header


def test_session_cookie_is_httponly(client: TestClient) -> None:
    identify(client)
    password(client)
    resp = client.post("/auth/signin/code", json={"code": CODE}, headers=ORIGIN)
    session_header = next(
        h.lower() for h in resp.headers.get_list("set-cookie") if h.startswith(f"{COOKIE}=")
    )
    assert "httponly" in session_header
    assert "samesite=lax" in session_header


def test_identify_is_rate_limited(client: TestClient) -> None:
    statuses = [
        client.post("/auth/signin/identify", json={"email": USER}, headers=ORIGIN).status_code
        for _ in range(11)
    ]
    assert statuses[-1] == 429


def test_passwords_and_codes_never_appear_in_responses_or_logs(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    bodies = [
        client.post("/auth/signin/identify", json={"email": USER}, headers=ORIGIN).text,
        client.post(
            "/auth/signin/password", json={"password": "Wrong-secret-9"}, headers=ORIGIN
        ).text,
        client.post("/auth/signin/password", json={"password": PASSWORD}, headers=ORIGIN).text,
        client.post("/auth/signin/code", json={"code": "975310"}, headers=ORIGIN).text,
        client.post("/auth/signin/code", json={"code": CODE}, headers=ORIGIN).text,
    ]
    out = caplog.text
    for secret in ("Wrong-secret-9", PASSWORD, "975310", CODE):
        assert all(secret not in body for body in bodies)
        assert secret not in out
    # Pre-sign-in events carry a fingerprint, not the address.
    assert "signin_identify" in out
    assert USER not in out.split("customer_login")[0]


def test_hosted_okta_login_is_off_with_the_mock_gateway(client: TestClient) -> None:
    assert client.get("/auth/login").status_code == 404
    assert client.get("/auth/callback?code=x&state=y").status_code == 404


# --- review follow-ups --------------------------------------------------------


class _SlowMock(MockGateway):
    """A gateway that yields to the event loop, like a real network call."""

    calls = 0

    async def verify_code(self, state: dict[str, Any], code: str) -> OtpResult:
        type(self).calls += 1
        await asyncio.sleep(0.05)
        return await super().verify_code(state, code)


def test_concurrent_codes_cannot_exceed_the_attempt_cap() -> None:
    client, _ = _make_client(gateway=_SlowMock(password=PASSWORD, code=CODE, lockout_threshold=3))
    identify(client)
    password(client)
    app = client.app
    txn_cookie = client.cookies.get(TXN_COOKIE)

    async def burst() -> list[dict[str, Any]]:
        transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", cookies={TXN_COOKIE: txn_cookie}
        ) as ac:
            # 8 wrong guesses plus the right code, all at once.
            guesses = [f"00000{i}" for i in range(8)] + [CODE]
            responses = await asyncio.gather(
                *(ac.post("/auth/signin/code", json={"code": g}, headers=ORIGIN) for g in guesses)
            )
            return [r.json() for r in responses]

    _SlowMock.calls = 0
    results = asyncio.run(burst())
    # At most 3 guesses ever reach the gateway for one attempt...
    assert _SlowMock.calls <= 3
    # ...and one attempt mints at most one session.
    assert sum(r["step"] == "done" for r in results) <= 1


class _ExpiringMock(MockGateway):
    async def verify_code(self, state: dict[str, Any], code: str) -> OtpResult:
        return OtpResult(OtpStatus.EXPIRED, state=state)


def test_an_expired_code_asks_for_a_resend_without_using_an_attempt() -> None:
    client, _ = _make_client(gateway=_ExpiringMock(password=PASSWORD, code=CODE))
    identify(client)
    password(client)
    for _ in range(5):
        result = code(client)
        assert result["step"] == "code"
        assert result["error"] == "code_expired"


class _LeakyGateway(MockGateway):
    async def identify(self, email: str) -> Any:
        raise httpx.ConnectError("https://okta.example/idp/idx?stateHandle=SECRET-STATE")


def test_provider_error_text_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    client, _ = _make_client(gateway=_LeakyGateway(password=PASSWORD, code=CODE))
    assert identify(client)["step"] == "failed"
    assert "SECRET-STATE" not in caplog.text
    assert "ConnectError" in caplog.text


class _OwnErrorGateway(MockGateway):
    async def identify(self, email: str) -> Any:
        raise GatewayError("identity provider timed out")


def test_gateway_errors_keep_their_safe_detail(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    client, _ = _make_client(gateway=_OwnErrorGateway(password=PASSWORD, code=CODE))
    assert identify(client)["step"] == "failed"
    assert "identity provider timed out" in caplog.text


def test_signin_answers_503_until_the_okta_gateway_is_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SIGNIN_GATEWAY", "okta")
    app = create_app()
    install_session_login(
        app, default_cookie_name=COOKIE, required=False, settings=_mock_settings()
    )
    install_signin(app)  # no gateway injected: reads SIGNIN_GATEWAY
    client = TestClient(app)
    assert client.get("/auth/signin/state").status_code == 503
    resp = client.post("/auth/signin/identify", json={"email": USER}, headers=ORIGIN)
    assert resp.status_code == 503


def test_staff_routing_works_while_the_customer_gateway_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # SIGNIN_GATEWAY=okta (IDX not built yet): customers get 503, but staff are
    # still handed to their own, working sign-in.
    monkeypatch.setenv("SIGNIN_GATEWAY", "okta")
    app = create_app()
    install_session_login(
        app, default_cookie_name=COOKIE, required=False, settings=_mock_settings()
    )
    install_signin(
        app,
        config=SigninConfig(
            staff_email_domains=frozenset({"mckesson.example"}),
            staff_signin_url="http://localhost:5174/auth/login",
        ),
    )
    client = TestClient(app)
    staff = client.post(
        "/auth/signin/identify", json={"email": "admin@mckesson.example"}, headers=ORIGIN
    )
    assert staff.status_code == 200
    assert staff.json()["step"] == "staff"
    customer = client.post("/auth/signin/identify", json={"email": USER}, headers=ORIGIN)
    assert customer.status_code == 503


def test_mock_gateway_refuses_to_start_outside_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("MOCK_SIGNIN_PASSWORD", PASSWORD)
    monkeypatch.setenv("MOCK_SIGNIN_CODE", CODE)
    with pytest.raises(ConfigError, match="local/development"):
        MockGateway.from_env()


def test_mock_gateway_needs_its_test_values() -> None:
    with pytest.raises(ConfigError):
        MockGateway(password="", code=CODE)


def test_local_identities_file_adds_test_users(tmp_path: Any) -> None:
    local = tmp_path / "mock_identities.local.json"
    local.write_text('{"users": [{"email": "Dev.Person@Example.com", "status": "ACTIVE"}]}')
    gateway = MockGateway(password=PASSWORD, code=CODE, local_fixture=local)
    client, _ = _make_client(gateway=gateway)
    assert identify(client, "dev.person@example.com")["step"] == "password"
    assert identify(client, USER)["step"] == "password"  # shared fixture still loaded


def test_missing_local_identities_file_is_fine(tmp_path: Any) -> None:
    gateway = MockGateway(password=PASSWORD, code=CODE, local_fixture=tmp_path / "absent.json")
    client, _ = _make_client(gateway=gateway)
    assert identify(client, USER)["step"] == "password"


# --- Phase 2: staff domain discovery and dev customer links -------------------


def test_staff_email_is_handed_to_the_staff_sign_in() -> None:
    cfg = SigninConfig(
        staff_email_domains=frozenset({"mckesson.example"}),
        staff_signin_url="http://localhost:5174/auth/login",
    )
    client, _ = _make_client(cfg)
    result = identify(client, "Admin@McKesson.example")
    assert result == {
        "step": "staff",
        "redirectTo": "http://localhost:5174/auth/login?login_hint=admin%40mckesson.example",
    }
    # Staff never start a customer attempt.
    assert TXN_COOKIE not in client.cookies
    assert password(client) == {"step": "email"}


def test_customer_emails_are_not_treated_as_staff() -> None:
    cfg = SigninConfig(
        staff_email_domains=frozenset({"mckesson.example"}),
        staff_signin_url="http://localhost:5174/auth/login",
    )
    client, _ = _make_client(cfg)
    assert identify(client)["step"] == "password"
    # A look-alike subdomain is not a staff domain.
    assert identify(client, "someone@evil.mckesson.example.com")["step"] == "not_found"


def test_staff_discovery_is_off_without_a_staff_sign_in_url() -> None:
    cfg = SigninConfig(staff_email_domains=frozenset({"mckesson.example"}))
    client, _ = _make_client(cfg)
    assert identify(client, "admin@mckesson.example")["step"] == "not_found"


def _use_mock_gateway_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGNIN_GATEWAY", "mock")
    monkeypatch.setenv("MOCK_SIGNIN_PASSWORD", PASSWORD)
    monkeypatch.setenv("MOCK_SIGNIN_CODE", CODE)


def _sign_in_fully(client: TestClient, email: str) -> None:
    identify(client, email)
    password(client)
    assert code(client)["step"] == "done"


def test_mock_identity_links_to_its_fixture_customer_without_a_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_mock_gateway_env(monkeypatch)
    client, _ = _make_client()
    _sign_in_fully(client, USER)
    me = client.get("/me").json()
    assert me["linked"] is True
    assert me["customerId"] == "cust-patel-ophthalmology"
    assert me["customerName"]


def test_mock_identity_without_a_customer_is_unlinked(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_mock_gateway_env(monkeypatch)
    client, _ = _make_client()
    _sign_in_fully(client, "unlinked.user@example.com")
    assert client.get("/me").json()["linked"] is False


def test_dev_customer_links_are_off_outside_the_mock_gateway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SIGNIN_GATEWAY", raising=False)
    client, _ = _make_client()
    _sign_in_fully(client, USER)
    assert client.get("/me").status_code == 503  # no database, no dev fallback
