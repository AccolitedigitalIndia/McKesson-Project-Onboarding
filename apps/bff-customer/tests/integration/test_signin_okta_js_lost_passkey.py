"""okta_js transport, lost passkey (3.11 / 3.12): hold the identity, replace the passkey, sign in.

The Okta token endpoint and key set are the fakes from test_signin_okta_js; the Management API
calls go to a fake replacer. Covers: no session before the new passkey, "Not now", the offer
only after a verified sign-in, and that nothing happens when the replacement is not configured.
"""

# ruff: noqa: F811
from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.signin import install_signin
from app.signin.config import SigninConfig
from app.signin.gateway import GatewayError
from app.signin.okta_idx_gateway import OktaIdxGateway
from auth_core.session_login import InMemorySessionStore, install_session_login
from fastapi.testclient import TestClient

from tests.integration.test_signin_okta_js import (  # noqa: F401  (fixtures used here)
    COOKIE,
    ORIGIN,
    STAFF_URL,
    TXN_COOKIE,
    USER,
    FakeOkta,
    _reset_rate_limits,
    _settings,
    complete,
    okta,
    start,
)

LOST = "/auth/signin/okta/lost-passkey"


class FakeReplacer:
    def __init__(self) -> None:
        self.started: list[str] = []
        self.replaced: list[dict[str, Any]] = []
        self.fail_replace = False
        self.during_replace: Any = None  # called while Okta is "swapping" the passkeys

    async def start(self, okta_user_id: str) -> tuple[str, dict[str, Any]]:
        self.started.append(okta_user_id)
        return "factor-1", {"challenge": "abc", "user": {"id": okta_user_id}}

    async def replace(
        self, okta_user_id: str, factor_id: str, credential: dict[str, Any], **kw: Any
    ) -> list[str]:
        if self.fail_replace:
            raise GatewayError("old passkeys could not all be removed")
        if self.during_replace is not None:
            self.during_replace()
        self.replaced.append({"user": okta_user_id, "factor": factor_id, "cred": credential, **kw})
        return ["cred-old"]


def build(
    okta: FakeOkta, replacer: FakeReplacer | None, **config: Any
) -> tuple[TestClient, InMemorySessionStore]:
    from app.main import create_app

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
            staff_email_domains=frozenset({"mckesson.example"}),
            staff_signin_url=STAFF_URL,
            **config,
        ),
        gateway=OktaIdxGateway(replacer),  # type: ignore[arg-type]
    )
    return TestClient(app, follow_redirects=False), store


@pytest.fixture
def replacer() -> FakeReplacer:
    return FakeReplacer()


@pytest.fixture
def client(okta: FakeOkta, replacer: FakeReplacer) -> TestClient:
    return build(okta, replacer)[0]


def lost_then_complete(client: TestClient) -> httpx.Response:
    state = start(client)["state"]
    assert client.post(LOST, headers=ORIGIN).status_code == 204
    return complete(client, state)


def test_lost_passkey_holds_the_identity_and_starts_no_session(client: TestClient) -> None:
    resp = lost_then_complete(client)

    assert resp.status_code == 200
    assert resp.json()["step"] == "replace_passkey"
    assert client.get("/auth/me").status_code == 401  # no session before the new passkey
    assert client.cookies.get(TXN_COOKIE)  # the held attempt


def test_new_passkey_replaces_then_signs_in(client: TestClient, replacer: FakeReplacer) -> None:
    lost_then_complete(client)

    opts = client.post("/auth/signin/passkey/replace/options", headers=ORIGIN)
    assert opts.json()["step"] == "replace_passkey"
    assert opts.json()["passkeyOptions"]["challenge"] == "abc"
    assert replacer.started == ["00uPATEL"]  # the Okta user comes from the verified token

    done = client.post(
        "/auth/signin/passkey/replace",
        json={"credential": {"id": "new", "response": {}}},
        headers=ORIGIN,
    )
    assert done.json()["step"] == "done"
    assert replacer.replaced[0]["user"] == "00uPATEL"
    assert replacer.replaced[0]["factor"] == "factor-1"
    assert client.get("/auth/me").json()["email"] == USER


def test_not_now_signs_in_and_changes_nothing(client: TestClient, replacer: FakeReplacer) -> None:
    lost_then_complete(client)

    done = client.post("/auth/signin/passkey/replace/skip", headers=ORIGIN)

    assert done.json()["step"] == "done"
    assert replacer.started == [] and replacer.replaced == []
    assert client.get("/auth/me").json()["email"] == USER


def test_failed_replacement_offers_a_retry_and_keeps_the_attempt(
    client: TestClient, replacer: FakeReplacer
) -> None:
    lost_then_complete(client)
    client.post("/auth/signin/passkey/replace/options", headers=ORIGIN)
    replacer.fail_replace = True

    failed = client.post(
        "/auth/signin/passkey/replace",
        json={"credential": {"id": "n", "response": {}}},
        headers=ORIGIN,
    )

    assert failed.json()["step"] == "replace_passkey"
    assert failed.json()["error"] == "passkey_failed"
    assert client.get("/auth/me").status_code == 401  # not signed in until it works or Not now


def test_without_the_lost_mark_sign_in_is_normal(client: TestClient) -> None:
    state = start(client)["state"]

    resp = complete(client, state)

    assert resp.json()["step"] == "done"
    assert client.get("/auth/me").json()["email"] == USER


def test_the_mark_alone_gives_no_access(client: TestClient) -> None:
    start(client)
    client.post(LOST, headers=ORIGIN)

    # No verified sign-in: the replace routes have nothing held to act on.
    opts = client.post("/auth/signin/passkey/replace/options", headers=ORIGIN)
    assert opts.json().get("passkeyOptions") is None
    assert client.get("/auth/me").status_code == 401


def test_a_wrong_state_does_not_reach_the_offer(client: TestClient) -> None:
    start(client)
    client.post(LOST, headers=ORIGIN)

    resp = complete(client, "not-the-state")

    assert resp.json()["step"] != "replace_passkey"
    assert client.get("/auth/me").status_code == 401


def test_not_configured_the_lost_mark_is_ignored(okta: FakeOkta) -> None:
    client, _ = build(okta, None)
    state = start(client)["state"]
    assert client.post(LOST, headers=ORIGIN).status_code == 204

    resp = complete(client, state)

    assert resp.json()["step"] == "done"  # signs in; no 3.12 offer
    assert client.get("/auth/me").json()["email"] == USER


@pytest.mark.parametrize(
    "amr",
    [["pwd"], ["email"], ["hwk"], [], "pwd email", None],
    ids=["password_only", "email_only", "passkey_only", "empty", "not_a_list", "absent"],
)
def test_a_token_without_both_factors_gets_no_offer(
    okta: FakeOkta, replacer: FakeReplacer, amr: Any
) -> None:
    client = build(okta, replacer)[0]
    okta.claim_overrides = {"amr": amr}

    resp = lost_then_complete(client)

    assert resp.json()["step"] == "done"  # normal sign-in, no 3.12 offer
    assert client.get("/auth/me").json()["email"] == USER
    opts = client.post("/auth/signin/passkey/replace/options", headers=ORIGIN)
    assert opts.json().get("passkeyOptions") is None
    assert replacer.started == [] and replacer.replaced == []


def test_the_required_factors_can_be_set(
    okta: FakeOkta, replacer: FakeReplacer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOST_PASSKEY_REQUIRED_AMR", "pwd,otp")
    client = build(okta, replacer)[0]
    okta.claim_overrides = {"amr": ["pwd", "otp"]}

    assert lost_then_complete(client).json()["step"] == "replace_passkey"


def test_start_up_fails_without_the_service_app_outside_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.signin import _gateway_from_env
    from auth_core.session_login import ConfigError

    for name in ("OKTA_ADMIN_ORG_URL", "OKTA_ADMIN_CLIENT_ID", "OKTA_ADMIN_PRIVATE_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("PASSKEY_REPLACEMENT_DISABLED", raising=False)
    cfg = SigninConfig(transport="okta_js")

    monkeypatch.setenv("ENVIRONMENT", "dev")
    with pytest.raises(ConfigError):
        _gateway_from_env(cfg)

    monkeypatch.setenv("PASSKEY_REPLACEMENT_DISABLED", "true")  # off on purpose
    assert _gateway_from_env(cfg) is not None

    monkeypatch.delenv("PASSKEY_REPLACEMENT_DISABLED")
    monkeypatch.setenv("ENVIRONMENT", "local")  # a developer's machine
    assert _gateway_from_env(cfg) is not None


def _held(client: TestClient) -> list[Any]:
    transactions = client.app.state.signin.transactions  # type: ignore[attr-defined]
    return [t for t in transactions._items.values() if t.held_identity is not None]


def test_the_held_step_expires_sooner_and_drops_the_okta_tokens(
    okta: FakeOkta, replacer: FakeReplacer, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.signin.transactions as transactions

    client = build(okta, replacer, replace_passkey_ttl_seconds=60)[0]
    lost_then_complete(client)
    held = _held(client)
    assert len(held) == 1  # the signed-in identity waits in memory
    assert held[0].ttl_seconds == 60  # not the 600 s of a whole attempt

    real_now = transactions.now
    monkeypatch.setattr(transactions, "now", lambda: real_now() + 61)

    opts = client.post("/auth/signin/passkey/replace/options", headers=ORIGIN)
    assert opts.json().get("passkeyOptions") is None  # the attempt is gone
    assert client.get("/auth/me").status_code == 401
    assert held[0].held_identity is None  # the tokens went with it
    assert _held(client) == []


def test_an_expired_held_step_is_swept_when_another_attempt_starts(
    okta: FakeOkta, replacer: FakeReplacer, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.signin.transactions as transactions

    client = build(okta, replacer, replace_passkey_ttl_seconds=60)[0]
    lost_then_complete(client)
    held = _held(client)[0]
    real_now = transactions.now
    monkeypatch.setattr(transactions, "now", lambda: real_now() + 61)

    client.cookies.clear()
    start(client)  # a new attempt on the same store sweeps the expired one

    assert held.held_identity is None


def test_a_swap_that_outlives_the_attempt_is_audited(
    okta: FakeOkta, replacer: FakeReplacer, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr("app.signin.router.audit", lambda name, **kw: events.append((name, kw)))
    client = build(okta, replacer)[0]
    lost_then_complete(client)
    client.post("/auth/signin/passkey/replace/options", headers=ORIGIN)
    # The attempt ends while Okta is swapping the passkeys.
    replacer.during_replace = lambda: client.app.state.signin.transactions._items.clear()  # type: ignore[attr-defined]

    resp = client.post(
        "/auth/signin/passkey/replace",
        json={"credential": {"id": "n", "response": {}}},
        headers=ORIGIN,
    )

    assert resp.json().get("step") != "done"
    assert client.get("/auth/me").status_code == 401  # not signed in: they sign in again
    assert any(
        name == "signin_passkey_replaced" and kw.get("result") == "ok_not_signed_in"
        for name, kw in events
    )


def test_an_ignored_lost_mark_is_logged(okta: FakeOkta, caplog: pytest.LogCaptureFixture) -> None:
    client, _ = build(okta, None)
    start(client)

    with caplog.at_level("DEBUG"):
        assert client.post(LOST, headers=ORIGIN).status_code == 204

    assert "okta_idx_lost_passkey_ignored" in caplog.text


def _pem_key() -> str:
    """A real (throwaway) RSA key: the Okta client parses it when it is built at start-up."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


_KEY = _pem_key()


def _admin_env(monkeypatch: pytest.MonkeyPatch, **overrides: str) -> None:
    values = {
        "OKTA_ADMIN_ORG_URL": "https://example.okta.com",
        "OKTA_ADMIN_CLIENT_ID": "0oaREALCLIENT",
        # As it sits in a Secret: newlines written as backslash + n (the loader turns them back).
        "OKTA_ADMIN_PRIVATE_KEY": _KEY.strip().replace(chr(10), chr(92) + "n"),
        "ENVIRONMENT": "dev",
        **overrides,
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("PASSKEY_REPLACEMENT_DISABLED", raising=False)
    monkeypatch.delenv("LOST_PASSKEY_REQUIRED_AMR", raising=False)


@pytest.mark.parametrize(
    "variable", ["OKTA_ADMIN_ORG_URL", "OKTA_ADMIN_CLIENT_ID", "OKTA_ADMIN_PRIVATE_KEY"]
)
@pytest.mark.parametrize("placeholder", ["REPLACE-ME", "replace_me", "<client id>", "CHANGE-ME"])
def test_a_placeholder_does_not_pass_the_start_up_check(
    monkeypatch: pytest.MonkeyPatch, variable: str, placeholder: str
) -> None:
    from app.signin import _gateway_from_env
    from auth_core.session_login import ConfigError

    _admin_env(monkeypatch, **{variable: placeholder})

    with pytest.raises(ConfigError):
        _gateway_from_env(SigninConfig(transport="okta_js"))

    monkeypatch.setenv("PASSKEY_REPLACEMENT_DISABLED", "true")  # off on purpose still boots
    assert _gateway_from_env(SigninConfig(transport="okta_js")) is not None


def test_real_looking_values_pass_the_start_up_check(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.signin import _gateway_from_env

    _admin_env(monkeypatch)

    assert _gateway_from_env(SigninConfig(transport="okta_js")) is not None


@pytest.mark.parametrize("weak", ["pwd", "email", "otp email", "pwd pwd", "PWD"])
def test_a_weak_required_factor_setting_is_refused(
    monkeypatch: pytest.MonkeyPatch, weak: str
) -> None:
    from app.signin import _gateway_from_env
    from app.signin.passkey_replacement import required_amr
    from auth_core.session_login import ConfigError

    _admin_env(monkeypatch)
    monkeypatch.setenv("LOST_PASSKEY_REQUIRED_AMR", weak)

    with pytest.raises(ConfigError):
        required_amr()
    with pytest.raises(ConfigError):  # and the API does not boot with it
        _gateway_from_env(SigninConfig(transport="okta_js"))


def test_an_empty_required_factor_setting_uses_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.signin.passkey_replacement import required_amr

    monkeypatch.setenv("LOST_PASSKEY_REQUIRED_AMR", "  ,  ")

    assert required_amr() == ("pwd", "email")


# ── The active-account check right before the offer ─────────────────────────────────────────────


def test_an_account_that_is_not_active_gets_no_offer(
    client: TestClient,
    replacer: FakeReplacer,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.data import onboard_users

    async def refuse(email: str) -> bool:
        return False

    monkeypatch.setattr(onboard_users, "may_offer_passkey_replacement", refuse)

    resp = lost_then_complete(client)

    # Both factors passed, but the offer (which removes every passkey) is never made: the
    # sign-in goes on as a normal one, and the session backend decides about the account.
    assert resp.json()["step"] != "replace_passkey"
    assert replacer.started == []
    assert "account_not_active" in caplog.text


def test_an_active_account_still_gets_the_offer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data import onboard_users

    asked: list[str] = []

    async def allow(email: str) -> bool:
        asked.append(email)
        return True

    monkeypatch.setattr(onboard_users, "may_offer_passkey_replacement", allow)

    assert lost_then_complete(client).json()["step"] == "replace_passkey"
    assert asked == [USER]
