"""Phase 3: invitation and activation, passkeys, password recovery, legal pages.

Runs against the scripted gateway (tests/support). Passkey tests build WebAuthn-shaped
credentials (the double checks challenge, origin and type, not signatures). The links an email
would carry are read from the gateway's outbox.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest
from app.limiter import limiter
from fastapi.testclient import TestClient

from tests.integration.test_signin_flow import (
    CODE,
    ORIGIN,
    PASSWORD,
    TXN_COOKIE,
    WEB_ORIGIN,
    _make_client,
    code,
    identify,
    password,
)

PENDING = "pending.invite@example.com"
NEW_PASSWORD = "Brand-new-Pass9"


@pytest.fixture(autouse=True)
def _reset_rate_limits() -> None:
    limiter.reset()


@pytest.fixture
def client() -> TestClient:
    return _make_client()[0]


def post(client: TestClient, path: str, body: object | None = None) -> dict[str, Any]:
    resp = client.post(path, json=body if body is not None else {}, headers=ORIGIN)
    assert resp.status_code == 200, resp.text
    return resp.json()


def outbox(client: TestClient) -> list[tuple[str, str]]:
    """The emails the gateway "sent": (kind, token), kind "activate" or "reset"."""
    return client.app.state.signin.gateway.outbox  # type: ignore[no-any-return]


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def credential(
    challenge: str, kind: str, cred_id: str = "cred-1", origin: str = WEB_ORIGIN
) -> dict:
    client_data = {"type": kind, "challenge": challenge, "origin": origin}
    return {
        "id": cred_id,
        "rawId": cred_id,
        "type": "public-key",
        "response": {"clientDataJSON": b64url(json.dumps(client_data).encode())},
    }


def activate_to_method(client: TestClient, token: str = "dev-invite-pending") -> dict[str, Any]:
    """Open the link (the Log In screen), then Continue: the method choice (2.6)."""
    started = post(client, "/auth/activation/start", {"token": token})
    assert started["step"] == "activation_signin"
    chosen = post(client, "/auth/activation/continue")
    assert chosen["step"] == "choose_method"
    return chosen


def activate_to_code(client: TestClient) -> dict[str, Any]:
    """Through the password path to the one emailed code (2.9)."""
    activate_to_method(client)
    post(client, "/auth/activation/method", {"method": "password"})
    return post(client, "/auth/activation/password", {"password": NEW_PASSWORD})


# --- invitation and activation -------------------------------------------------


def test_invitation_opens_the_log_in_screen_for_the_invited_email(client: TestClient) -> None:
    result = post(client, "/auth/activation/start", {"token": "dev-invite-pending"})
    assert result["step"] == "activation_signin"
    assert result["email"] == PENDING
    assert result["customerName"] == "Riverside Care Center, Inc."
    # A refresh shows the same screen.
    state = client.get("/auth/signin/state").json()
    assert (state["step"], state["email"]) == ("activation_signin", PENDING)


def test_continue_goes_straight_to_the_method_choice(client: TestClient) -> None:
    post(client, "/auth/activation/start", {"token": "dev-invite-pending"})
    result = post(client, "/auth/activation/continue")
    assert result["step"] == "choose_method"
    assert result["maskedEmail"] == "p••••••@example.com"
    assert "email" not in result
    # No code before the sign-in is created: the old email check is gone.
    assert (
        client.post("/auth/activation/verify", json={"code": CODE}, headers=ORIGIN).status_code
        == 404
    )
    # Continuing again does nothing new.
    assert post(client, "/auth/activation/continue")["step"] == "choose_method"


def test_only_the_activation_signin_step_has_the_full_email(client: TestClient) -> None:
    activate_to_method(client)
    assert "email" not in client.get("/auth/signin/state").json()


def test_continue_needs_an_open_invitation(client: TestClient) -> None:
    assert post(client, "/auth/activation/continue")["step"] == "email"


def test_expired_and_unknown_invitations_show_2_5(client: TestClient) -> None:
    assert post(client, "/auth/activation/start", {"token": "dev-invite-expired"})["step"] == (
        "invitation_expired"
    )
    assert post(client, "/auth/activation/start", {"token": "not-a-real-token"})["step"] == (
        "invitation_expired"
    )


def test_invitation_for_an_existing_account_shows_2_2b(client: TestClient) -> None:
    result = post(client, "/auth/activation/start", {"token": "dev-invite-existing"})
    assert result["step"] == "existing_account"
    assert result["maskedEmail"].endswith("@patelophthalmology.example")


def test_password_path_asks_for_the_one_code_after_the_password(client: TestClient) -> None:
    assert activate_to_method(client)["step"] == "choose_method"
    assert post(client, "/auth/activation/method", {"method": "password"})["step"] == (
        "create_password"
    )
    weak = post(client, "/auth/activation/password", {"password": "short"})
    assert weak["error"] == "password_policy"
    assert set(weak["failedRules"]) == {"min_length", "uppercase", "number", "special"}
    code_step = post(client, "/auth/activation/password", {"password": NEW_PASSWORD})
    assert code_step["step"] == "enroll_mfa"
    assert code_step["maxAttempts"] == 3
    assert "hasPasskey" not in code_step
    # The code was just sent, so an immediate resend waits out the cooldown.
    assert post(client, "/auth/activation/mfa/resend")["error"] == "resend_too_soon"
    ready = post(client, "/auth/activation/mfa", {"code": CODE})
    assert ready["step"] == "account_ready"
    assert ready["redirectTo"] == "/"
    assert client.get("/auth/me").json()["email"] == PENDING
    # The new password works for the next sign-in, and the old shared one does not.
    client.post("/auth/logout", headers=ORIGIN)
    identify(client, PENDING)
    assert password(client, PASSWORD)["error"] == "invalid_password"
    assert password(client, NEW_PASSWORD)["step"] == "code"


def test_activation_steps_cannot_be_skipped(client: TestClient) -> None:
    post(client, "/auth/activation/start", {"token": "dev-invite-pending"})
    # Nothing before Continue on the Log In screen.
    for path, body in (
        ("/auth/activation/method", {"method": "password"}),
        ("/auth/activation/password", {"password": NEW_PASSWORD}),
        ("/auth/activation/mfa", {"code": CODE}),
    ):
        assert post(client, path, body)["step"] == "activation_signin"
    post(client, "/auth/activation/continue")
    # No password or code before the method is chosen.
    assert post(client, "/auth/activation/password", {"password": NEW_PASSWORD})["step"] == (
        "choose_method"
    )
    assert post(client, "/auth/activation/mfa", {"code": CODE})["step"] == "choose_method"


def test_wrong_email_codes_lock_the_invitation(client: TestClient) -> None:
    activate_to_code(client)
    first = post(client, "/auth/activation/mfa", {"code": "000000"})
    assert (first["error"], first["attempt"], first["maxAttempts"]) == ("invalid_code", 1, 3)
    post(client, "/auth/activation/mfa", {"code": "000001"})
    assert post(client, "/auth/activation/mfa", {"code": "000002"})["step"] == (
        "verification_locked"
    )
    # Even the right code is refused now; only a new invitation helps.
    assert post(client, "/auth/activation/mfa", {"code": CODE})["step"] == "verification_locked"
    sent = post(client, "/auth/activation/resend-invitation")
    assert sent["step"] == "invitation_sent"
    kind, token = outbox(client)[-1]
    assert kind == "activate" and token.startswith("dev-invite-")


def test_passkey_path_asks_for_the_one_code_after_the_passkey(client: TestClient) -> None:
    activate_to_method(client)
    chosen = post(client, "/auth/activation/method", {"method": "passkey"})
    assert chosen["step"] == "create_passkey"
    options = chosen["passkeyOptions"]
    assert options["rp"]["id"] == "localhost"
    assert options["authenticatorSelection"]["userVerification"] == "required"
    code_step = post(
        client,
        "/auth/activation/passkey",
        {"credential": credential(options["challenge"], "webauthn.create")},
    )
    assert (code_step["step"], code_step["hasPasskey"]) == ("enroll_mfa", True)
    assert client.get("/auth/me").status_code == 401  # not signed in before the code
    assert client.get("/auth/signin/state").json()["hasPasskey"] is True
    ready = post(client, "/auth/activation/mfa", {"code": CODE})
    assert ready["step"] == "account_ready"
    assert client.get("/auth/me").status_code == 200


def test_nothing_is_saved_to_the_account_before_the_code() -> None:
    a, _ = _make_client()
    # A link holder creates a passkey, and another one a password, but neither
    # enters the emailed code.
    activate_to_method(a)
    options = post(a, "/auth/activation/method", {"method": "passkey"})["passkeyOptions"]
    post(
        a,
        "/auth/activation/passkey",
        {"credential": credential(options["challenge"], "webauthn.create", "held-cred")},
    )
    b = TestClient(a.app, follow_redirects=False)
    assert activate_to_code(b)["step"] == "enroll_mfa"  # held NEW_PASSWORD
    c = TestClient(a.app, follow_redirects=False)
    assert identify(c, PENDING)["step"] == "not_activated"

    # The real owner activates in their own attempt, with their own passkey, so
    # an abandoned password saved too early would still be on the account.
    owner = TestClient(a.app, follow_redirects=False)
    activate_to_method(owner)
    options = post(owner, "/auth/activation/method", {"method": "passkey"})["passkeyOptions"]
    post(
        owner,
        "/auth/activation/passkey",
        {"credential": credential(options["challenge"], "webauthn.create", "owner-cred")},
    )
    assert post(owner, "/auth/activation/mfa", {"code": CODE})["step"] == "account_ready"
    # A late code in an abandoned attempt changes nothing now.
    assert post(b, "/auth/activation/mfa", {"code": CODE})["step"] != "account_ready"
    assert post(a, "/auth/activation/mfa", {"code": CODE})["step"] != "account_ready"

    # Neither abandoned credential reached the account.
    d = TestClient(a.app, follow_redirects=False)
    assert identify(d, PENDING)["step"] == "passkey"
    allowed = post(d, "/auth/signin/passkey/options")["passkeyOptions"]["allowCredentials"]
    assert allowed == [{"type": "public-key", "id": "owner-cred"}]  # not "held-cred"
    assert post(d, "/auth/signin/method", {"method": "password"})["step"] == "password"
    assert password(d, NEW_PASSWORD)["error"] == "invalid_password"


def test_a_bad_passkey_falls_back_to_the_method_choice(client: TestClient) -> None:
    activate_to_method(client)
    options = post(client, "/auth/activation/method", {"method": "passkey"})["passkeyOptions"]
    for bad in (
        credential("wrong-challenge", "webauthn.create"),
        credential(options["challenge"], "webauthn.get"),
        credential(options["challenge"], "webauthn.create", origin="https://evil.example"),
    ):
        post(client, "/auth/activation/method", {"method": "passkey"})
        result = post(client, "/auth/activation/passkey", {"credential": bad})
        assert result["step"] == "choose_method"
        assert result["error"] == "passkey_failed"


def test_request_a_new_invitation_never_reveals_the_account(client: TestClient) -> None:
    for email in (PENDING, "nobody@example.com", "demo@example.com"):
        assert post(client, "/auth/activation/request-invitation", {"email": email})["step"] == (
            "invitation_sent"
        )


# --- sign-in: not activated (3.16) and passkeys (3.3) --------------------------


def test_not_activated_account_shows_3_16_and_can_resend(client: TestClient) -> None:
    assert identify(client, PENDING)["step"] == "not_activated"
    sent = post(client, "/auth/signin/resend-invitation")
    assert sent["step"] == "invitation_sent"
    assert outbox(client)[-1][0] == "activate"
    assert TXN_COOKIE not in client.cookies


def _activate_with_passkey(client: TestClient, cred_id: str = "cred-xyz") -> None:
    activate_to_method(client)
    options = post(client, "/auth/activation/method", {"method": "passkey"})["passkeyOptions"]
    post(
        client,
        "/auth/activation/passkey",
        {"credential": credential(options["challenge"], "webauthn.create", cred_id)},
    )
    assert post(client, "/auth/activation/mfa", {"code": CODE})["step"] == "account_ready"
    client.post("/auth/logout", headers=ORIGIN)


def test_passkey_accounts_start_on_3_3_and_sign_in_with_a_passkey(client: TestClient) -> None:
    _activate_with_passkey(client)
    first = identify(client, PENDING)
    assert first["step"] == "passkey"
    assert first["hasPasskey"] is True
    options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
    assert options["allowCredentials"] == [{"type": "public-key", "id": "cred-xyz"}]
    done = post(
        client,
        "/auth/signin/passkey",
        {"credential": credential(options["challenge"], "webauthn.get", "cred-xyz")},
    )
    assert done["step"] == "done"
    assert client.get("/auth/me").json()["email"] == PENDING


def test_an_unknown_passkey_is_refused(client: TestClient) -> None:
    _activate_with_passkey(client)
    identify(client, PENDING)
    options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
    result = post(
        client,
        "/auth/signin/passkey",
        {"credential": credential(options["challenge"], "webauthn.get", "someone-elses")},
    )
    assert result["error"] == "passkey_failed"
    assert client.get("/auth/me").status_code == 401


def test_switching_between_passkey_and_password(client: TestClient) -> None:
    _activate_with_passkey(client)
    identify(client, PENDING)
    assert post(client, "/auth/signin/method", {"method": "password"})["step"] == "password"
    assert post(client, "/auth/signin/method", {"method": "passkey"})["step"] == "passkey"


def test_accounts_without_a_passkey_are_not_offered_one(client: TestClient) -> None:
    # 3.1 shows "Use a passkey" only when hasPasskey is true.
    result = identify(client)
    assert result["step"] == "password"
    assert result["hasPasskey"] is False


def test_accounts_without_a_passkey_cannot_switch_to_one(client: TestClient) -> None:
    identify(client)
    assert post(client, "/auth/signin/method", {"method": "passkey"})["step"] == "password"
    assert post(client, "/auth/signin/passkey/options")["step"] == "password"


# --- password recovery -----------------------------------------------------------


def test_recovery_always_answers_check_your_email(client: TestClient) -> None:
    for email in ("demo@example.com", "nobody@example.com", PENDING):
        result = post(client, "/auth/recovery/start", {"email": email})
        assert result["step"] == "reset_sent"
    # Only real, active accounts get a link: the unknown address and the pending one got none.
    assert [kind for kind, _ in outbox(client)] == ["reset"]  # demo@example.com only


def _reset_token(client: TestClient, email: str = "demo@example.com") -> str:
    post(client, "/auth/recovery/start", {"email": email})
    kind, token = outbox(client)[-1]
    assert kind == "reset"
    return token


def test_reset_link_sets_a_new_password_once(client: TestClient) -> None:
    token = _reset_token(client)
    assert post(client, "/auth/recovery/token", {"token": token})["step"] == "set_new_password"
    weak = post(client, "/auth/recovery/password", {"password": "weakpass"})
    assert weak["error"] == "password_policy"
    assert post(client, "/auth/recovery/password", {"password": NEW_PASSWORD})["step"] == (
        "password_updated"
    )
    # Single use.
    assert post(client, "/auth/recovery/token", {"token": token})["step"] == "reset_expired"
    # The new password signs in.
    identify(client, "demo@example.com")
    assert password(client, NEW_PASSWORD)["step"] == "code"
    assert code(client)["step"] == "done"


def test_an_unknown_reset_link_shows_3_9(client: TestClient) -> None:
    assert post(client, "/auth/recovery/token", {"token": "nope-nope-nope"})["step"] == (
        "reset_expired"
    )


def test_a_reset_unlocks_a_locked_account(client: TestClient) -> None:
    identify(client)
    for wrong in ("x1", "x2", "x3"):
        password(client, wrong)
    assert identify(client)["step"] == "locked"
    from tests.integration.test_signin_flow import USER

    token = _reset_token(client, USER)
    post(client, "/auth/recovery/token", {"token": token})
    post(client, "/auth/recovery/password", {"password": NEW_PASSWORD})
    assert identify(client)["step"] == "password"


def test_recovery_resend_has_a_cooldown(client: TestClient) -> None:
    post(client, "/auth/recovery/start", {"email": "demo@example.com"})
    assert post(client, "/auth/recovery/resend")["error"] == "resend_too_soon"


def test_recovery_posts_need_same_origin(client: TestClient) -> None:
    assert (
        client.post("/auth/recovery/start", json={"email": "demo@example.com"}).status_code == 403
    )
    assert client.post(
        "/auth/activation/start", json={"token": "dev-invite-pending"}
    ).status_code == (403)
    assert client.post("/auth/activation/continue").status_code == 403


def test_tokens_and_passwords_never_reach_the_logs(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    token = _reset_token(client)
    post(client, "/auth/recovery/token", {"token": token})
    post(client, "/auth/recovery/password", {"password": NEW_PASSWORD})
    post(client, "/auth/activation/start", {"token": "dev-invite-pending"})
    for secret in (token, NEW_PASSWORD, "dev-invite-pending"):
        assert secret not in caplog.text


# --- Phase 3 review follow-ups -----------------------------------------------------


def test_locking_verification_disables_the_invitation_link(client: TestClient) -> None:
    activate_to_code(client)
    for wrong in ("000000", "000001", "000002"):
        post(client, "/auth/activation/mfa", {"code": wrong})
    # Reopening the same link cannot buy three more guesses.
    assert post(client, "/auth/activation/start", {"token": "dev-invite-pending"})["step"] == (
        "invitation_expired"
    )


def test_a_stale_activation_attempt_cannot_change_an_active_account() -> None:
    a, _ = _make_client()
    b = TestClient(a.app, follow_redirects=False)
    # Both browsers open the same invitation.
    activate_to_method(a)
    activate_to_method(b)
    # B finishes with a password.
    post(b, "/auth/activation/method", {"method": "password"})
    post(b, "/auth/activation/password", {"password": NEW_PASSWORD})
    assert post(b, "/auth/activation/mfa", {"code": CODE})["step"] == "account_ready"
    # A's leftover attempt must not overwrite the password or add a passkey.
    post(a, "/auth/activation/method", {"method": "password"})
    result = post(a, "/auth/activation/password", {"password": "Other-Pass-123"})
    assert result["step"] == "create_password"
    assert result["error"] == "password_policy"


def test_passkey_sign_in_attempts_are_capped(client: TestClient) -> None:
    _activate_with_passkey(client)
    identify(client, PENDING)
    for _ in range(2):
        options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
        bad = credential(options["challenge"], "webauthn.get", "not-registered")
        assert (
            post(client, "/auth/signin/passkey", {"credential": bad})["error"] == "passkey_failed"
        )
    options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
    bad = credential(options["challenge"], "webauthn.get", "not-registered")
    assert post(client, "/auth/signin/passkey", {"credential": bad})["step"] == "failed"


def test_a_passkey_challenge_is_single_use(client: TestClient) -> None:
    _activate_with_passkey(client, "cred-once")
    identify(client, PENDING)
    options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
    wrong = credential(options["challenge"], "webauthn.get", "someone-else")
    post(client, "/auth/signin/passkey", {"credential": wrong})
    # Replaying the same challenge with the right credential no longer works.
    right = credential(options["challenge"], "webauthn.get", "cred-once")
    assert post(client, "/auth/signin/passkey", {"credential": right})["error"] == "passkey_failed"


def test_generic_mode_never_reveals_passkey_accounts() -> None:
    from app.signin.config import EnumerationMode, SigninConfig

    client, _ = _make_client(SigninConfig(enumeration_mode=EnumerationMode.GENERIC))
    _activate_with_passkey(client)
    with_passkey = identify(client, PENDING)
    unknown = identify(client, "nobody@example.com")
    without_passkey = identify(client, "demo@example.com")
    for result in (with_passkey, unknown, without_passkey):
        assert result["step"] == "password"
        assert result["hasPasskey"] is True


def test_a_password_reset_ends_existing_sessions(client: TestClient) -> None:
    identify(client, "demo@example.com")
    password(client)
    code(client)
    assert client.get("/auth/me").status_code == 200
    other = TestClient(client.app, follow_redirects=False)
    token = _reset_token(other)
    post(other, "/auth/recovery/token", {"token": token})
    post(other, "/auth/recovery/password", {"password": NEW_PASSWORD})
    assert client.get("/auth/me").status_code == 401


def test_a_new_reset_link_replaces_older_ones(client: TestClient) -> None:
    from app.limiter import limiter as _limiter

    first = _reset_token(client)
    client.app.state.signin.recent_sends.clear()  # skip the per-recipient cooldown
    _limiter.reset()
    second = _reset_token(client)
    assert post(client, "/auth/recovery/token", {"token": first})["step"] == "reset_expired"
    assert post(client, "/auth/recovery/token", {"token": second})["step"] == "set_new_password"


def test_one_inbox_is_not_flooded(client: TestClient) -> None:
    first = post(client, "/auth/recovery/start", {"email": "demo@example.com"})
    second = post(client, "/auth/recovery/start", {"email": "demo@example.com"})
    assert first["step"] == second["step"] == "reset_sent"
    assert len(outbox(client)) == 1  # the second send was skipped silently


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "has spaces", "response": {}},
        {"id": "ok", "response": "not-a-dict"},
        {"id": "x" * 5000, "response": {}},
        {"id": "ok", "response": {"clientDataJSON": "a" * 20000}},
    ],
)
def test_passkey_payloads_are_bounded(client: TestClient, bad: dict) -> None:
    identify(client)
    resp = client.post("/auth/signin/passkey", json={"credential": bad}, headers=ORIGIN)
    assert resp.status_code == 422
