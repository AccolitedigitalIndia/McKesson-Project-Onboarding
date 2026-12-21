"""okta_js password recovery: the BFF opens the attempt and closes it.

The browser runs Okta's reset itself. These tests cover what the BFF owns: the staff handoff,
the attempt cookie, and /finish, which ends the user's sessions only when Okta shows the password
changed after the attempt began. The invitation service (account state) is faked.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from app.limiter import limiter
from app.main import create_app
from app.signin import install_signin, recovery_state_client
from app.signin.config import EnumerationMode, SigninConfig
from app.signin.gateway import GatewayError
from app.signin.okta_idx_gateway import OktaIdxGateway
from app.signin.recovery_state_client import RecoveryState
from auth_core.session_login import InMemorySessionStore, Session, Settings, install_session_login
from fastapi.testclient import TestClient

WEB_ORIGIN = "http://localhost:5173"
COOKIE = "bff_customer_session"
TXN_COOKIE = f"{COOKIE}_signin"
ORIGIN = {"origin": WEB_ORIGIN}
USER = "amit.patel@patelophthalmology.example"
STAFF = "someone@mckesson.example"
SUB = "00uPATEL"


def _settings() -> Settings:
    issuer = "https://customer.okta.example.test/oauth2/default"
    return Settings(
        issuer=issuer,
        client_id="0oaCUSTOMER",
        client_secret="client-secret",
        redirect_uri=f"{WEB_ORIGIN}/auth/callback",
        web_origin=WEB_ORIGIN,
        cookie_secure=False,
        session_idle_seconds=1800,
        session_absolute_seconds=28800,
        token_url=f"{issuer}/v1/token",
        jwks_url=f"{issuer}/v1/keys",
        cookie_name=COOKIE,
    )


@pytest.fixture(autouse=True)
def _reset_rate_limits() -> None:
    limiter.reset()


class FakeState:
    """Scripts what the invitation service says about the account."""

    def __init__(self) -> None:
        self.answer: RecoveryState | None | Exception = None
        self.asked: list[str] = []

    async def __call__(self, config: SigninConfig, email: str) -> RecoveryState | None:
        self.asked.append(email)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def account(monkeypatch: pytest.MonkeyPatch) -> FakeState:
    fake = FakeState()
    monkeypatch.setattr(recovery_state_client, "get_recovery_state", fake)
    return fake


def _client(
    mode: EnumerationMode = EnumerationMode.GENERIC,
) -> tuple[TestClient, InMemorySessionStore]:
    app = create_app()
    store = InMemorySessionStore()
    install_session_login(
        app,
        default_cookie_name=COOKIE,
        required=False,
        settings=_settings(),
        store=store,
        http_client_factory=lambda: httpx.AsyncClient(),
    )
    install_signin(
        app,
        config=SigninConfig(
            transport="okta_js",
            enumeration_mode=mode,
            staff_email_domains=frozenset({"mckesson.example"}),
            staff_signin_url="http://localhost:8001/auth/login",
        ),
        gateway=OktaIdxGateway(),
    )
    return TestClient(app, follow_redirects=False), store


_STATES: dict[int, str] = {}  # the `state` /start returned, per client (the browser echoes it)


def _start(client: TestClient, email: str = USER) -> dict[str, Any]:
    resp = client.post("/auth/recovery/okta/start", json={"email": email}, headers=ORIGIN)
    assert resp.status_code == 200, resp.text
    body: dict[str, Any] = resp.json()
    if body.get("state"):
        _STATES[id(client)] = body["state"]
    return body


def _finish_raw(client: TestClient, state: str | None = None) -> httpx.Response:
    """POST /finish with the state of this client's attempt (or the one given)."""
    echoed = state if state is not None else _STATES.get(id(client), "no-state")
    return client.post("/auth/recovery/okta/finish", json={"state": echoed}, headers=ORIGIN)


def _finish(client: TestClient, state: str | None = None) -> dict[str, Any]:
    resp = _finish_raw(client, state)
    assert resp.status_code == 200, resp.text
    body: dict[str, Any] = resp.json()
    return body


def _changed(seconds_from_now: int) -> RecoveryState:
    when = datetime.now(UTC) + timedelta(seconds=seconds_from_now)
    return RecoveryState(status="ACTIVE", password_changed=when, sub=SUB)


def _session_for(store: InMemorySessionStore, sub: str, idp_user_id: str = "") -> None:
    now = time.time()
    session = Session(
        sub=sub,
        email=USER,
        groups=[],
        access_token="t",
        refresh_token=None,
        access_expires_at=now + 3600,
        created_at=now,
        last_seen_at=now,
        idp_user_id=idp_user_id,
    )
    store.create(session)


def test_start_returns_state_and_sets_the_attempt_cookie(account: FakeState) -> None:
    client, _ = _client()

    body = _start(client)

    assert body["step"] == "idx"
    assert len(body["state"]) >= 32
    assert client.cookies.get(TXN_COOKIE)


def test_start_redirects_a_staff_email_to_the_staff_app(account: FakeState) -> None:
    client, _ = _client()

    body = _start(client, STAFF)

    assert body["step"] == "staff"
    assert "localhost:8001" in body["redirectTo"]
    assert TXN_COOKIE not in client.cookies


def test_start_for_a_non_active_account_in_explicit_mode_is_not_found(
    account: FakeState, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data import onboard_users

    async def inactive(email: str) -> bool | None:
        return False

    monkeypatch.setattr(onboard_users, "has_active_account", inactive)
    client, _ = _client(EnumerationMode.EXPLICIT)

    body = _start(client)

    assert body["step"] == "not_found"
    assert TXN_COOKIE not in client.cookies


def test_start_in_explicit_mode_is_a_503_not_a_not_found_when_the_database_could_not_tell(
    account: FakeState, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data import onboard_users

    async def could_not_tell(email: str) -> bool | None:
        return None  # an error, a timeout, or the lookup cap

    monkeypatch.setattr(onboard_users, "is_db_enabled", lambda: True)
    monkeypatch.setattr(onboard_users, "has_active_account", could_not_tell)
    client, _ = _client(EnumerationMode.EXPLICIT)

    response = client.post("/auth/recovery/okta/start", json={"email": USER}, headers=ORIGIN)

    assert response.status_code == 503
    assert "not_found" not in response.text  # a real customer is not told they have no account
    assert TXN_COOKIE not in client.cookies  # and no reset was started


def test_start_in_explicit_mode_goes_on_when_there_is_no_database_at_all(
    account: FakeState, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data import onboard_users

    async def no_database(email: str) -> bool | None:
        return None

    monkeypatch.setattr(onboard_users, "is_db_enabled", lambda: False)
    monkeypatch.setattr(onboard_users, "has_active_account", no_database)
    client, _ = _client(EnumerationMode.EXPLICIT)

    body = _start(client)

    assert body["step"] == "idx"


def test_start_shares_one_database_lookup_between_its_two_questions(
    account: FakeState, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data import onboard_users

    shared: list[bool] = []
    monkeypatch.setattr(onboard_users, "share_lookup", lambda: shared.append(True))
    client, _ = _client()

    _start(client)

    assert shared == [True]


def test_finish_ends_sessions_when_the_password_changed_after_start(account: FakeState) -> None:
    client, store = _client()
    _session_for(store, SUB)
    _start(client)
    account.answer = _changed(+5)

    body = _finish(client)

    assert body["step"] == "password_updated"
    assert store.delete_for_sub(SUB) == 0  # already ended by /finish


def test_finish_does_not_end_sessions_when_the_password_is_unchanged(account: FakeState) -> None:
    client, store = _client()
    _session_for(store, SUB)
    _start(client)
    account.answer = _changed(-3600)  # changed long before this attempt: the victim case

    body = _finish(client)

    assert body["step"] == "failed"
    assert store.delete_for_sub(SUB) == 1  # still there: /finish did not end it


def test_finish_without_an_attempt_is_the_failed_screen(account: FakeState) -> None:
    client, _ = _client()

    body = _finish(client)

    assert body["step"] == "failed"
    assert body["reference"]


def test_finish_keeps_the_attempt_when_the_account_state_cannot_be_read(
    account: FakeState,
) -> None:
    client, _ = _client()
    _start(client)
    account.answer = GatewayError("invitation service is not configured")

    assert _finish_raw(client).status_code == 503  # not a definitive answer: no failed screen

    # The same attempt still works once the service answers: the reset is not lost.
    account.answer = _changed(+5)
    assert _finish(client)["step"] == "password_updated"


def test_finish_keeps_the_attempt_when_the_service_is_unreachable(account: FakeState) -> None:
    client, _ = _client()
    _start(client)
    account.answer = httpx.ConnectTimeout("timed out")

    assert _finish_raw(client).status_code == 503

    account.answer = _changed(+5)
    assert _finish(client)["step"] == "password_updated"


def test_finish_ends_the_sessions_found_by_the_okta_user_id_not_the_token_sub(
    account: FakeState,
) -> None:
    client, store = _client()
    # The token's `sub` can be the login name; the Okta user id is `idp_user_id`.
    _session_for(store, sub=USER, idp_user_id=SUB)
    _start(client)
    account.answer = _changed(+5)

    body = _finish(client)

    assert body["step"] == "password_updated"
    assert store.delete_for_idp_user_id(SUB) == 0  # ended by /finish
    assert store.delete_for_sub(USER) == 0


def test_finish_ends_database_sessions_by_the_okta_user_id(
    account: FakeState, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data import onboard_users

    ended_for: list[str] = []

    async def end(okta_user_id: str) -> int:
        ended_for.append(okta_user_id)
        return 2

    monkeypatch.setattr(onboard_users, "end_sessions_for_okta_user", end)
    client, _ = _client()
    _start(client)
    account.answer = _changed(+5)

    assert _finish(client)["step"] == "password_updated"
    assert ended_for == [SUB]


def test_a_database_failure_while_ending_sessions_is_logged_and_not_hidden(
    account: FakeState, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from app.data import onboard_users
    from sqlalchemy.exc import OperationalError

    async def broken(okta_user_id: str) -> int:
        raise OperationalError("DELETE", {}, Exception("db down"))

    monkeypatch.setattr(onboard_users, "end_sessions_for_okta_user", broken)
    client, _ = _client()
    _start(client)
    account.answer = _changed(+5)

    with caplog.at_level("ERROR"):
        body = _finish(client)

    assert body["step"] == "password_updated"  # the password did change
    assert "recovery_sessions_end_failed" in caplog.text


def test_finish_with_another_attempts_state_ends_nobody_and_closes_the_attempt(
    account: FakeState,
) -> None:
    client, store = _client()
    _session_for(store, SUB, idp_user_id=SUB)
    _start(client)
    account.answer = _changed(+5)

    body = _finish(client, state="state-of-some-other-attempt")

    assert body["step"] == "failed"
    assert account.asked == []  # the account was never read
    assert store.delete_for_idp_user_id(SUB) == 1  # still there
    assert _finish(client)["step"] == "failed"  # the attempt is gone


def test_finish_without_a_state_is_refused(account: FakeState) -> None:
    client, _ = _client()
    _start(client)

    resp = client.post("/auth/recovery/okta/finish", headers=ORIGIN)

    assert resp.status_code == 422


@pytest.mark.parametrize(("seconds", "step"), [(-30, "password_updated"), (-120, "failed")])
def test_finish_allows_a_little_clock_skew_between_okta_and_the_bff(
    account: FakeState, seconds: int, step: str
) -> None:
    client, _ = _client()
    _start(client)
    account.answer = _changed(seconds)  # Okta stamped the change this long before our start

    assert _finish(client)["step"] == step


def test_finish_uses_the_attempt_once(account: FakeState) -> None:
    client, _ = _client()
    _start(client)
    account.answer = _changed(+5)
    assert _finish(client)["step"] == "password_updated"

    assert _finish(client)["step"] == "failed"


def test_finish_logs_a_warning_when_the_account_is_not_active_and_never_the_email(
    account: FakeState, caplog: pytest.LogCaptureFixture
) -> None:
    client, _ = _client()
    _start(client)
    account.answer = RecoveryState(
        status="RECOVERY", password_changed=datetime.now(UTC) + timedelta(seconds=5), sub=SUB
    )

    with caplog.at_level("WARNING"):
        body = _finish(client)

    assert body["step"] == "failed"  # not "Password updated": the account is not usable
    text = caplog.text
    assert "recovery_account_state_unexpected" in text
    assert "RECOVERY" in text
    assert USER not in text


def test_state_during_a_recovery_attempt_is_the_email_step(account: FakeState) -> None:
    client, _ = _client()
    _start(client)

    resp = client.get("/auth/signin/state")

    assert resp.status_code == 200
    assert resp.json()["step"] == "email"


def test_finish_for_a_locked_out_account_ends_sessions_but_is_not_password_updated(
    account: FakeState,
) -> None:
    client, store = _client()
    _session_for(store, SUB)
    _start(client)
    account.answer = RecoveryState(
        status="LOCKED_OUT", password_changed=datetime.now(UTC) + timedelta(seconds=5), sub=SUB
    )

    body = _finish(client)

    assert body["step"] == "failed"
    assert store.delete_for_sub(SUB) == 0  # the password did change, so sessions still ended


def test_the_recovery_attempt_outlives_the_sign_in_attempt_ttl(account: FakeState) -> None:
    client, _ = _client()
    config = SigninConfig(transport="okta_js")

    resp = client.post("/auth/recovery/okta/start", json={"email": USER}, headers=ORIGIN)

    assert f"Max-Age={config.activation_ttl_seconds}" in resp.headers["set-cookie"]
    assert config.activation_ttl_seconds > config.transaction_ttl_seconds


def test_start_staff_domain_address_of_a_customer_is_reset_as_a_customer(
    account: FakeState, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data import onboard_users

    async def user_kind(email: str) -> str | None:
        return "external"

    monkeypatch.setattr(onboard_users, "user_kind", user_kind)
    client, _ = _client()

    body = _start(client, STAFF)

    assert body["step"] == "idx"
    assert TXN_COOKIE in client.cookies
