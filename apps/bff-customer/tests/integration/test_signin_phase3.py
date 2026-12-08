"""Phase 3: invitation and activation, passkeys, password recovery, legal pages.

Runs against the scripted gateway (tests/support). Passkey tests build WebAuthn-shaped
credentials (the double checks challenge, origin and type, not signatures). The links an email
would carry are read from the gateway's outbox.
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest
from app.limiter import limiter
from app.signin.config import EnumerationMode, SigninConfig
from app.signin.gateway import GatewayError, PasskeyOptions, PasswordResult, PasswordSetResult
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
from tests.support.scripted_gateway import ScriptedGateway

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


def activate_to_password(client: TestClient, token: str = "dev-invite-pending") -> dict[str, Any]:
    """Open the link (the Log In screen), then Continue: Create password (step 1 of 3)."""
    started = post(client, "/auth/activation/start", {"token": token})
    assert started["step"] == "activation_signin"
    result = post(client, "/auth/activation/continue")
    assert result["step"] == "create_password"
    return result


def activate_to_passkey(client: TestClient) -> dict[str, Any]:
    """Through the password to Set up a passkey (step 2 of 3), with its creation options."""
    activate_to_password(client)
    result = post(client, "/auth/activation/password", {"password": NEW_PASSWORD})
    assert result["step"] == "create_passkey"
    return result


def activate_to_code(client: TestClient, cred_id: str = "cred-1") -> dict[str, Any]:
    """Password, then passkey: the one emailed code (2.9, step 3 of 3)."""
    options = activate_to_passkey(client)["passkeyOptions"]
    return post(
        client,
        "/auth/activation/passkey",
        {"credential": credential(options["challenge"], "webauthn.create", cred_id)},
    )


# --- invitation and activation -------------------------------------------------


def test_invitation_opens_the_log_in_screen_for_the_invited_email(client: TestClient) -> None:
    result = post(client, "/auth/activation/start", {"token": "dev-invite-pending"})
    assert result["step"] == "activation_signin"
    assert result["email"] == PENDING
    assert result["customerName"] == "Riverside Care Center, Inc."
    # A refresh shows the same screen.
    state = client.get("/auth/signin/state").json()
    assert (state["step"], state["email"]) == ("activation_signin", PENDING)


def test_continue_goes_straight_to_create_password(client: TestClient) -> None:
    post(client, "/auth/activation/start", {"token": "dev-invite-pending"})
    result = post(client, "/auth/activation/continue")
    assert result["step"] == "create_password"
    assert result["maskedEmail"] == "p••••••@example.com"
    assert "email" not in result
    # There is no method choice any more.
    for gone in ("/auth/activation/method", "/auth/activation/back", "/auth/activation/verify"):
        assert client.post(gone, json={}, headers=ORIGIN).status_code == 404
    # Continuing again does nothing new.
    assert post(client, "/auth/activation/continue")["step"] == "create_password"


def test_only_the_activation_signin_step_has_the_full_email(client: TestClient) -> None:
    activate_to_password(client)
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


def test_activation_is_password_then_passkey_then_the_email_code(client: TestClient) -> None:
    activate_to_password(client)
    weak = post(client, "/auth/activation/password", {"password": "short"})
    assert (weak["step"], weak["error"]) == ("create_password", "password_policy")
    assert set(weak["failedRules"]) == {"min_length", "uppercase", "number", "special"}

    passkey_step = post(client, "/auth/activation/password", {"password": NEW_PASSWORD})
    assert passkey_step["step"] == "create_passkey"
    assert "error" not in passkey_step
    options = passkey_step["passkeyOptions"]
    assert options["rp"]["id"] == "localhost"
    assert options["authenticatorSelection"]["userVerification"] == "required"
    # A refresh asks for fresh options: a new, single-use challenge.
    fresh = post(client, "/auth/activation/passkey/options")["passkeyOptions"]
    assert fresh["challenge"] != options["challenge"]

    code_step = post(
        client,
        "/auth/activation/passkey",
        {"credential": credential(fresh["challenge"], "webauthn.create", "cred-new")},
    )
    assert (code_step["step"], code_step["hasPasskey"]) == ("enroll_mfa", True)
    assert code_step["maxAttempts"] == 3
    assert client.get("/auth/me").status_code == 401  # not signed in before the code
    assert client.get("/auth/signin/state").json()["hasPasskey"] is True
    # The code was just sent, so an immediate resend waits out the cooldown.
    assert post(client, "/auth/activation/mfa/resend")["error"] == "resend_too_soon"

    ready = post(client, "/auth/activation/mfa", {"code": CODE})
    assert ready["step"] == "account_ready"
    assert ready["redirectTo"] == "/"
    assert client.get("/auth/me").json()["email"] == PENDING

    # Both were saved: the passkey and the new password sign in (each with the code).
    client.post("/auth/logout", headers=ORIGIN)
    assert identify(client, PENDING)["step"] == "passkey"
    allowed = post(client, "/auth/signin/passkey/options")["passkeyOptions"]["allowCredentials"]
    assert allowed == [{"type": "public-key", "id": "cred-new"}]
    assert post(client, "/auth/signin/method", {"method": "password"})["step"] == "password"
    assert password(client, PASSWORD)["error"] == "invalid_password"
    assert password(client, NEW_PASSWORD)["step"] == "code"


def test_activation_steps_cannot_be_skipped(client: TestClient) -> None:
    post(client, "/auth/activation/start", {"token": "dev-invite-pending"})
    # Nothing before Continue on the Log In screen.
    for path, body in (
        ("/auth/activation/password", {"password": NEW_PASSWORD}),
        ("/auth/activation/passkey/options", None),
        ("/auth/activation/passkey/skip", None),
        ("/auth/activation/mfa", {"code": CODE}),
    ):
        assert post(client, path, body)["step"] == "activation_signin"
    post(client, "/auth/activation/continue")
    # No passkey, skip or code before the password.
    for path, body in (
        ("/auth/activation/passkey/options", None),
        ("/auth/activation/passkey/skip", None),
        ("/auth/activation/mfa", {"code": CODE}),
    ):
        assert post(client, path, body)["step"] == "create_password"
    post(client, "/auth/activation/password", {"password": NEW_PASSWORD})
    # No code before the passkey (or skipping it), and the password is not asked again.
    assert post(client, "/auth/activation/mfa", {"code": CODE})["step"] == "create_passkey"
    assert post(client, "/auth/activation/password", {"password": NEW_PASSWORD})["step"] == (
        "create_passkey"
    )


def test_wrong_email_codes_lock_the_invitation(client: TestClient) -> None:
    activate_to_code(client)
    first = post(client, "/auth/activation/mfa", {"code": "000000"})
    assert (first["error"], first["attempt"], first["maxAttempts"]) == ("invalid_code", 1, 3)
    assert first["hasPasskey"] is True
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


def test_a_device_without_passkeys_skips_to_the_code_with_a_password_only(
    client: TestClient,
) -> None:
    activate_to_passkey(client)
    code_step = post(client, "/auth/activation/passkey/skip")
    assert code_step["step"] == "enroll_mfa"
    assert "hasPasskey" not in code_step
    assert post(client, "/auth/activation/mfa", {"code": CODE})["step"] == "account_ready"
    # A password-only account goes straight to the password at sign-in.
    client.post("/auth/logout", headers=ORIGIN)
    result = identify(client, PENDING)
    assert (result["step"], result["hasPasskey"]) == ("password", False)
    assert password(client, NEW_PASSWORD)["step"] == "code"


def test_a_bad_passkey_stays_on_the_passkey_step_and_can_be_skipped(client: TestClient) -> None:
    options = activate_to_passkey(client)["passkeyOptions"]
    for bad in (
        credential("wrong-challenge", "webauthn.create"),
        credential(options["challenge"], "webauthn.get"),
        credential(options["challenge"], "webauthn.create", origin="https://evil.example"),
    ):
        options = post(client, "/auth/activation/passkey/options")["passkeyOptions"]
        result = post(client, "/auth/activation/passkey", {"credential": bad})
        assert (result["step"], result["error"]) == ("create_passkey", "passkey_failed")
    # A refresh still shows the failure, and a retry gets fresh options with it.
    assert client.get("/auth/signin/state").json()["error"] == "passkey_failed"
    retry = post(client, "/auth/activation/passkey/options")
    assert (retry["error"], bool(retry["passkeyOptions"])) == ("passkey_failed", True)
    # The held password survived the failures: skipping finishes with it.
    assert post(client, "/auth/activation/passkey/skip")["step"] == "enroll_mfa"
    assert post(client, "/auth/activation/mfa", {"code": CODE})["step"] == "account_ready"
    client.post("/auth/logout", headers=ORIGIN)
    identify(client, PENDING)
    assert password(client, NEW_PASSWORD)["step"] == "code"


def test_nothing_is_saved_to_the_account_before_the_code() -> None:
    a, _ = _make_client()
    # Two link holders set a password and a passkey, but neither enters the code.
    assert activate_to_code(a, "held-cred")["step"] == "enroll_mfa"
    b = TestClient(a.app, follow_redirects=False)
    activate_to_passkey(b)
    assert post(b, "/auth/activation/passkey/skip")["step"] == "enroll_mfa"
    c = TestClient(a.app, follow_redirects=False)
    assert identify(c, PENDING)["step"] == "not_activated"

    # The real owner activates in their own attempt, with their own password and passkey.
    owner = TestClient(a.app, follow_redirects=False)
    activate_to_password(owner)
    options = post(owner, "/auth/activation/password", {"password": "Owner-Pass-123"})[
        "passkeyOptions"
    ]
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
    activate_to_code(client, cred_id)
    assert post(client, "/auth/activation/mfa", {"code": CODE})["step"] == "account_ready"
    client.post("/auth/logout", headers=ORIGIN)


def test_passkey_accounts_choose_and_a_passkey_still_needs_the_code(client: TestClient) -> None:
    _activate_with_passkey(client)
    first = identify(client, PENDING)
    assert first["step"] == "passkey"  # 3.3: choose password or passkey
    assert first["hasPasskey"] is True
    options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
    assert options["allowCredentials"] == [{"type": "public-key", "id": "cred-xyz"}]
    code_step = post(
        client,
        "/auth/signin/passkey",
        {"credential": credential(options["challenge"], "webauthn.get", "cred-xyz")},
    )
    # The passkey is the first factor only: the emailed code comes next.
    assert code_step["step"] == "code"
    assert code_step["maxAttempts"] == 3
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/signin/state").json()["step"] == "code"
    # The passkey is not asked again, and the method cannot be switched now.
    assert post(client, "/auth/signin/passkey/options")["step"] == "code"
    assert post(client, "/auth/signin/method", {"method": "password"})["step"] == "code"
    assert code(client)["step"] == "done"
    assert client.get("/auth/me").json()["email"] == PENDING


def test_the_code_after_a_passkey_has_the_same_attempt_cap(client: TestClient) -> None:
    _activate_with_passkey(client)
    identify(client, PENDING)
    options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
    post(
        client,
        "/auth/signin/passkey",
        {"credential": credential(options["challenge"], "webauthn.get", "cred-xyz")},
    )
    for wrong in ("000000", "000001"):
        assert code(client, wrong)["error"] == "invalid_code"
    assert code(client, "000002")["step"] == "failed"
    assert client.get("/auth/me").status_code == 401


def test_an_unknown_passkey_is_refused(client: TestClient) -> None:
    _activate_with_passkey(client)
    identify(client, PENDING)
    options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
    result = post(
        client,
        "/auth/signin/passkey",
        {"credential": credential(options["challenge"], "webauthn.get", "someone-elses")},
    )
    assert (result["step"], result["error"]) == ("passkey", "passkey_failed")
    assert post(client, "/auth/signin/code", {"code": CODE})["step"] == "passkey"
    assert client.get("/auth/me").status_code == 401


def test_switching_between_passkey_and_password(client: TestClient) -> None:
    _activate_with_passkey(client)
    identify(client, PENDING)
    assert post(client, "/auth/signin/method", {"method": "password"})["step"] == "password"
    assert post(client, "/auth/signin/method", {"method": "passkey"})["step"] == "passkey"


def test_accounts_without_a_passkey_go_straight_to_the_password(client: TestClient) -> None:
    # No choice screen: 3.1 directly, and it offers no passkey.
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
    # Both browsers open the same invitation; A gets as far as the passkey step.
    options = activate_to_passkey(a)["passkeyOptions"]
    activate_to_password(b)
    # B finishes (password, no passkey).
    post(b, "/auth/activation/password", {"password": "Other-Pass-123"})
    post(b, "/auth/activation/passkey/skip")
    assert post(b, "/auth/activation/mfa", {"code": CODE})["step"] == "account_ready"
    # A's leftover attempt must not add a passkey or overwrite the password.
    post(
        a,
        "/auth/activation/passkey",
        {"credential": credential(options["challenge"], "webauthn.create", "stale-cred")},
    )
    assert post(a, "/auth/activation/mfa", {"code": CODE})["step"] != "account_ready"
    c = TestClient(a.app, follow_redirects=False)
    assert identify(c, PENDING)["hasPasskey"] is False
    assert password(c, NEW_PASSWORD)["error"] == "invalid_password"
    # A fresh attempt that reaches the password step is refused too.
    d = TestClient(a.app, follow_redirects=False)
    assert post(d, "/auth/activation/start", {"token": "dev-invite-pending"})["step"] != (
        "activation_signin"
    )


class _Gate:
    """Holds one provider call until the test lets it go, so a race is ordered by events and not by
    sleeps (a sleep-based race fails on a slow machine)."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def wait_entered(self) -> None:
        await asyncio.wait_for(self.entered.wait(), timeout=10)

    def open(self) -> None:
        self.release.set()


class _DelayedMock(ScriptedGateway):
    """A gateway whose slow provider calls can be held and released by the test.

    `hold(name)` makes the next call of that name (``options``, ``skip``, ``signin_options``,
    ``password``) wait at the provider until the returned gate is opened. The activation
    password-set and invitation-revoke calls still use a plain delay."""

    def __init__(self) -> None:
        super().__init__(password=PASSWORD, code=CODE, lockout_threshold=3)
        self.options_fail = False
        self.signin_options_fail = False
        self._gates: dict[str, _Gate] = {}
        # Activation: the password-set and invitation-revoke calls, slow, and how often each ran.
        self.set_password_delay = 0.0
        self.set_password_calls = 0
        self.revoke_delay = 0.0

    def hold(self, name: str) -> _Gate:
        gate = self._gates[name] = _Gate()
        return gate

    async def _held(self, name: str) -> None:
        gate = self._gates.pop(name, None)  # only the first call is held
        if gate is not None:
            gate.entered.set()
            await gate.release.wait()

    async def passkey_registration_options(self, state: dict[str, Any]) -> PasskeyOptions:
        await self._held("options")
        if self.options_fail:
            raise GatewayError("provider timed out")
        return await super().passkey_registration_options(state)

    async def skip_passkey(self, state: dict[str, Any]) -> dict[str, Any]:
        await self._held("skip")
        return await super().skip_passkey(state)

    async def verify_password(self, state: dict[str, Any], password: str) -> PasswordResult:
        await self._held("password")
        return await super().verify_password(state, password)

    async def set_initial_password(self, state: dict[str, Any], password: str) -> PasswordSetResult:
        self.set_password_calls += 1
        await asyncio.sleep(self.set_password_delay)
        return await super().set_initial_password(state, password)

    async def revoke_invitation(self, state: dict[str, Any]) -> None:
        await asyncio.sleep(self.revoke_delay)
        await super().revoke_invitation(state)

    async def passkey_signin_options(self, state: dict[str, Any]) -> PasskeyOptions:
        await self._held("signin_options")
        if self.signin_options_fail:
            raise GatewayError("provider timed out")
        return await super().passkey_signin_options(state)


def _at_once(client: TestClient, *calls: tuple[float, str, object | None]) -> list[dict[str, Any]]:
    """Send (start delay, path, body) requests concurrently on client's attempt."""
    cookie = client.cookies.get(TXN_COOKIE)
    assert cookie is not None

    async def run() -> list[dict[str, Any]]:
        transport = httpx.ASGITransport(app=client.app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", cookies={TXN_COOKIE: cookie}
        ) as ac:

            async def one(delay: float, path: str, body: object | None) -> dict[str, Any]:
                await asyncio.sleep(delay)
                resp = await ac.post(path, json=body or {}, headers=ORIGIN)
                return dict(resp.json())

            return list(await asyncio.gather(*(one(*c) for c in calls)))

    return asyncio.run(run())


def _scenario(
    client: TestClient,
    steps: Callable[[Callable[..., Awaitable[dict[str, Any]]]], Awaitable[Any]],
) -> Any:
    """Run `steps(call)` on client's attempt in one event loop. `call(path, body)` posts and
    returns the JSON; every call and the whole scenario time out, so a broken guard fails fast."""
    cookie = client.cookies.get(TXN_COOKIE)
    assert cookie is not None

    async def run() -> Any:
        transport = httpx.ASGITransport(app=client.app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", cookies={TXN_COOKIE: cookie}
        ) as ac:

            async def call(path: str, body: object | None = None) -> dict[str, Any]:
                resp = await asyncio.wait_for(
                    ac.post(path, json=body or {}, headers=ORIGIN), timeout=10
                )
                return dict(resp.json())

            return await asyncio.wait_for(steps(call), timeout=30)

    return asyncio.run(run())


def test_late_passkey_options_cannot_pull_the_code_step_back() -> None:
    gateway = _DelayedMock()
    client, _ = _make_client(gateway=gateway)
    activate_to_passkey(client)
    options = gateway.hold("options")

    async def steps(call: Callable[..., Awaitable[dict[str, Any]]]) -> tuple[Any, Any]:
        # A refresh asks for options; the skip lands while that call is in flight.
        refresh = asyncio.create_task(call("/auth/activation/passkey/options"))
        await options.wait_entered()
        skipped = await call("/auth/activation/passkey/skip")
        options.open()
        return await refresh, skipped

    late, skipped = _scenario(client, steps)
    assert skipped["step"] == "enroll_mfa"
    assert late["step"] == "enroll_mfa"
    assert client.get("/auth/signin/state").json()["step"] == "enroll_mfa"
    assert post(client, "/auth/activation/mfa", {"code": CODE})["step"] == "account_ready"


def test_a_late_failing_options_call_keeps_the_progressed_attempt() -> None:
    gateway = _DelayedMock()
    client, _ = _make_client(gateway=gateway)
    activate_to_passkey(client)
    gateway.options_fail = True
    options = gateway.hold("options")

    async def steps(call: Callable[..., Awaitable[dict[str, Any]]]) -> tuple[Any, Any]:
        # The options call fails at the provider after a skip has reached the code:
        # the stale failure must not end the attempt that moved on.
        refresh = asyncio.create_task(call("/auth/activation/passkey/options"))
        await options.wait_entered()
        skipped = await call("/auth/activation/passkey/skip")
        options.open()
        return await refresh, skipped

    late, skipped = _scenario(client, steps)
    assert skipped["step"] == "enroll_mfa"
    assert late["step"] == "enroll_mfa"
    assert post(client, "/auth/activation/mfa", {"code": CODE})["step"] == "account_ready"


def test_a_late_second_skip_cannot_reset_the_code_attempts() -> None:
    gateway = _DelayedMock()
    client, _ = _make_client(gateway=gateway)
    activate_to_passkey(client)
    skip = gateway.hold("skip")

    async def steps(call: Callable[..., Awaitable[dict[str, Any]]]) -> tuple[Any, Any, Any]:
        first = asyncio.create_task(call("/auth/activation/passkey/skip"))
        await skip.wait_entered()
        # The duplicate arrives while the first waits on the provider: it is refused with the
        # step it found and never reaches the provider, so it cannot reset the attempts. (If the
        # guard were gone it would block here, and the call timeout would fail the test.)
        second = await call("/auth/activation/passkey/skip")
        skip.open()
        answered = await first
        # The first reached the code; a wrong code is the first attempt.
        return answered, second, await call("/auth/activation/mfa", {"code": "000000"})

    first, second, wrong = _scenario(client, steps)
    assert (first["step"], second["step"]) == ("enroll_mfa", "create_passkey")
    assert wrong["attempt"] == 1
    # The attempt still counts: the next wrong code is the second, not the first.
    assert post(client, "/auth/activation/mfa", {"code": "000001"})["attempt"] == 2
    assert post(client, "/auth/activation/mfa", {"code": "000002"})["step"] == (
        "verification_locked"
    )


def _signin_at_passkey_choice() -> tuple[TestClient, _DelayedMock, str]:
    """A passkey account on the 3.3 choice screen, with a challenge in hand."""
    gateway = _DelayedMock()
    client, _ = _make_client(gateway=gateway)
    _activate_with_passkey(client)
    assert identify(client, PENDING)["step"] == "passkey"
    challenge = post(client, "/auth/signin/passkey/options")["passkeyOptions"]["challenge"]
    return client, gateway, challenge


def test_late_signin_passkey_options_cannot_break_the_code() -> None:
    client, gateway, challenge = _signin_at_passkey_choice()
    # A refresh asks for options; the passkey reaches the code meanwhile.
    options = gateway.hold("signin_options")

    async def steps(call: Callable[..., Awaitable[dict[str, Any]]]) -> tuple[Any, Any]:
        refresh = asyncio.create_task(call("/auth/signin/passkey/options"))
        await options.wait_entered()
        signed = await call(
            "/auth/signin/passkey",
            {"credential": credential(challenge, "webauthn.get", "cred-xyz")},
        )
        options.open()
        return await refresh, signed

    late, signed = _scenario(client, steps)
    assert (signed["step"], late["step"]) == ("code", "code")
    # The late options did not overwrite the verified state: the code works.
    assert code(client)["step"] == "done"


def test_a_late_failing_signin_options_call_keeps_the_progressed_attempt() -> None:
    client, gateway, challenge = _signin_at_passkey_choice()
    gateway.signin_options_fail = True
    options = gateway.hold("signin_options")

    async def steps(call: Callable[..., Awaitable[dict[str, Any]]]) -> tuple[Any, Any]:
        refresh = asyncio.create_task(call("/auth/signin/passkey/options"))
        await options.wait_entered()
        signed = await call(
            "/auth/signin/passkey",
            {"credential": credential(challenge, "webauthn.get", "cred-xyz")},
        )
        options.open()
        return await refresh, signed

    late, signed = _scenario(client, steps)
    assert (signed["step"], late["step"]) == ("code", "code")
    assert code(client)["step"] == "done"


def test_a_late_password_cannot_reset_the_code_attempts() -> None:
    client, gateway, challenge = _signin_at_passkey_choice()
    post(client, "/auth/signin/method", {"method": "password"})
    password = gateway.hold("password")

    async def steps(call: Callable[..., Awaitable[dict[str, Any]]]) -> tuple[Any, ...]:
        # The password is in flight when the customer switches back, signs in
        # with the passkey and tries a wrong code; then the password answers.
        pending = asyncio.create_task(call("/auth/signin/password", {"password": NEW_PASSWORD}))
        await password.wait_entered()
        switched = await call("/auth/signin/method", {"method": "passkey"})
        signed = await call(
            "/auth/signin/passkey",
            {"credential": credential(challenge, "webauthn.get", "cred-xyz")},
        )
        wrong = await call("/auth/signin/code", {"code": "000000"})
        password.open()
        return await pending, switched, signed, wrong

    late, _switched, signed, wrong = _scenario(client, steps)
    assert signed["step"] == "code"
    assert wrong["attempt"] == 1
    assert late["step"] == "code"
    # The attempt still counts: the next wrong code is the second.
    assert code(client, "000001")["attempt"] == 2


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
    # Everyone gets the password-or-passkey choice, whether or not (or how) the account exists.
    for result in (with_passkey, unknown, without_passkey):
        assert result["step"] == "passkey"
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


def test_a_double_submitted_activation_password_reaches_the_provider_once() -> None:
    gateway = _DelayedMock()
    client, _ = _make_client(gateway=gateway)
    activate_to_password(client)
    gateway.set_password_delay = 0.2
    first, second = _at_once(
        client,
        (0, "/auth/activation/password", {"password": NEW_PASSWORD}),
        (0.05, "/auth/activation/password", {"password": NEW_PASSWORD}),
    )
    # The duplicate is refused with the step it found; it never replays the consumed state.
    assert (first["step"], second["step"]) == ("create_passkey", "create_password")
    assert gateway.set_password_calls == 1
    # The attempt survived: the passkey step goes on.
    assert post(client, "/auth/activation/passkey/skip")["step"] == "enroll_mfa"


def test_a_code_in_flight_cannot_sign_in_after_the_activation_lock() -> None:
    gateway = _DelayedMock()
    client, _ = _make_client(gateway=gateway)
    activate_to_passkey(client)
    assert post(client, "/auth/activation/passkey/skip")["step"] == "enroll_mfa"
    for wrong in ("000001", "000002"):
        assert post(client, "/auth/activation/mfa", {"code": wrong})["step"] == "enroll_mfa"
    gateway.revoke_delay = 0.3
    # The third wrong code locks and waits on the revoke; the correct code arrives meanwhile.
    locked, right = _at_once(
        client,
        (0, "/auth/activation/mfa", {"code": "000003"}),
        (0.1, "/auth/activation/mfa", {"code": CODE}),
    )
    assert locked["step"] == "verification_locked"
    assert right["step"] != "account_ready"
    assert "redirectTo" not in right
    assert post(client, "/auth/activation/mfa", {"code": CODE})["step"] == "verification_locked"


def test_generic_mode_gives_every_caller_the_same_passkey_options_shape() -> None:
    shapes = []
    for email in ("nobody@example.com", "demo@example.com", PENDING):
        gateway = _DelayedMock()
        client, _ = _make_client(SigninConfig(enumeration_mode=EnumerationMode.GENERIC), gateway)
        if email == PENDING:
            _activate_with_passkey(client)
        assert identify(client, email)["step"] == "passkey"
        options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
        shapes.append(options["allowCredentials"])
    # An account's real credential ids never show: nothing tells the three callers apart.
    assert shapes == [[], [], []]
