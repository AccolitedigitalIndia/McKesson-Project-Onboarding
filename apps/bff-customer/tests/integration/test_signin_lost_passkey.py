"""Lost or unavailable passkey (3.11 / 3.12).

"Can't use your passkey?" sends the customer to the password; after the password and the
emailed code, a new passkey is offered before the session starts. A new passkey replaces
every old one; "Not now" keeps the old one. Runs against the scripted test gateway.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from app.limiter import limiter
from app.signin.gateway import GatewayError, OtpResult, PasskeyOptions
from fastapi.testclient import TestClient

from tests.integration.test_signin_flow import (
    CODE,
    ORIGIN,
    PASSWORD,
    _make_client,
    code,
    identify,
    password,
)
from tests.integration.test_signin_phase3 import (
    NEW_PASSWORD,
    PENDING,
    _activate_with_passkey,
    _at_once,
    credential,
    post,
)
from tests.support.scripted_gateway import ScriptedGateway


@pytest.fixture(autouse=True)
def _reset_rate_limits() -> None:
    limiter.reset()


class _ReplaceMock(ScriptedGateway):
    """Lets a test slow down or break the replacement calls."""

    def __init__(self) -> None:
        super().__init__(password=PASSWORD, code=CODE, lockout_threshold=3)
        self.replace_options_fail = False
        self.replace_delay = 0.0

    async def passkey_replacement_options(self, state: dict[str, Any]) -> PasskeyOptions:
        if self.replace_options_fail:
            raise GatewayError("provider timed out")
        return await super().passkey_replacement_options(state)

    async def replace_passkey(self, state: dict[str, Any], credential: dict[str, Any]) -> OtpResult:
        await asyncio.sleep(self.replace_delay)
        return await super().replace_passkey(state, credential)


def _passkey_account(gateway: ScriptedGateway | None = None) -> TestClient:
    """An activated account with passkey "cred-old", on the 3.3 choice screen."""
    client, _ = _make_client(gateway=gateway)
    _activate_with_passkey(client, "cred-old")
    assert identify(client, PENDING)["step"] == "passkey"
    return client


def _to_replace_step(client: TestClient) -> dict[str, Any]:
    """3.11 "Can't use your passkey?", the password, then the code: 3.12."""
    lost = post(client, "/auth/signin/passkey/lost")
    assert (lost["step"], lost["lostPasskey"]) == ("password", True)
    assert password(client, NEW_PASSWORD)["step"] == "code"
    result = code(client)
    assert result["step"] == "replace_passkey"
    return dict(result)


def _new_passkey(client: TestClient, cred_id: str = "cred-new") -> dict[str, Any]:
    options = post(client, "/auth/signin/passkey/replace/options")["passkeyOptions"]
    return post(
        client,
        "/auth/signin/passkey/replace",
        {"credential": credential(options["challenge"], "webauthn.create", cred_id)},
    )


def _allowed_passkeys(client: TestClient) -> list[str]:
    """Sign out, start a new sign-in and read which passkeys it accepts."""
    client.post("/auth/logout", headers=ORIGIN)
    assert identify(client, PENDING)["step"] == "passkey"
    options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
    return [c["id"] for c in options["allowCredentials"]]


def test_a_lost_passkey_is_replaced_after_the_password_and_the_code() -> None:
    client = _passkey_account()
    _to_replace_step(client)
    # Both factors passed, but the session waits for the new passkey or "Not now".
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/signin/state").json()["step"] == "replace_passkey"

    options = post(client, "/auth/signin/passkey/replace/options")["passkeyOptions"]
    # The old passkey may still be on this device: it must not block the new one.
    assert options["excludeCredentials"] == []
    done = post(
        client,
        "/auth/signin/passkey/replace",
        {"credential": credential(options["challenge"], "webauthn.create", "cred-new")},
    )
    assert done["step"] == "done"
    assert client.get("/auth/me").json()["email"] == PENDING
    # The new passkey replaced the old one.
    assert _allowed_passkeys(client) == ["cred-new"]


def test_the_old_passkey_no_longer_signs_in_after_a_replacement() -> None:
    client = _passkey_account()
    _to_replace_step(client)
    assert _new_passkey(client)["step"] == "done"
    client.post("/auth/logout", headers=ORIGIN)
    identify(client, PENDING)
    options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
    result = post(
        client,
        "/auth/signin/passkey",
        {"credential": credential(options["challenge"], "webauthn.get", "cred-old")},
    )
    assert (result["step"], result["error"]) == ("passkey", "passkey_failed")


def test_not_now_signs_in_and_keeps_the_old_passkey() -> None:
    client = _passkey_account()
    _to_replace_step(client)
    assert post(client, "/auth/signin/passkey/replace/skip")["step"] == "done"
    assert client.get("/auth/me").json()["email"] == PENDING
    assert _allowed_passkeys(client) == ["cred-old"]


def test_a_failed_new_passkey_can_be_retried_or_skipped() -> None:
    client = _passkey_account()
    _to_replace_step(client)
    options = post(client, "/auth/signin/passkey/replace/options")["passkeyOptions"]
    bad = post(
        client,
        "/auth/signin/passkey/replace",
        {"credential": credential(options["challenge"], "webauthn.get", "cred-new")},
    )
    assert (bad["step"], bad["error"]) == ("replace_passkey", "passkey_failed")
    assert client.get("/auth/me").status_code == 401
    # A refresh shows the failure, so the screen offers a retry and "Not now".
    state = client.get("/auth/signin/state").json()
    assert (state["step"], state["error"]) == ("replace_passkey", "passkey_failed")
    # The challenge was single use: replaying it fails too.
    replay = post(
        client,
        "/auth/signin/passkey/replace",
        {"credential": credential(options["challenge"], "webauthn.create", "cred-new")},
    )
    assert replay["error"] == "passkey_failed"
    # A fresh try works.
    assert _new_passkey(client)["step"] == "done"
    assert _allowed_passkeys(client) == ["cred-new"]


def test_a_provider_failure_offers_not_now_instead_of_ending_the_sign_in() -> None:
    gateway = _ReplaceMock()
    client = _passkey_account(gateway)
    _to_replace_step(client)
    gateway.replace_options_fail = True
    result = post(client, "/auth/signin/passkey/replace/options")
    assert (result["step"], result["error"]) == ("replace_passkey", "passkey_failed")
    assert "reference" not in result
    assert post(client, "/auth/signin/passkey/replace/skip")["step"] == "done"
    assert client.get("/auth/me").status_code == 200


def test_the_replacement_steps_need_both_factors_first() -> None:
    client = _passkey_account()
    replace_calls = (
        ("/auth/signin/passkey/replace/options", None),
        ("/auth/signin/passkey/replace/skip", None),
        ("/auth/signin/passkey/replace", {"credential": credential("x", "webauthn.create")}),
    )
    # On the choice screen, on the password and on the code: each call only reports the step.
    for expected in ("passkey", "password", "code"):
        if expected == "password":
            post(client, "/auth/signin/passkey/lost")
        if expected == "code":
            password(client, NEW_PASSWORD)
        for path, body in replace_calls:
            assert post(client, path, body)["step"] == expected
    assert client.get("/auth/me").status_code == 401


def test_the_mock_refuses_replacement_options_before_both_factors() -> None:
    gateway = ScriptedGateway(password=PASSWORD, code=CODE)
    with pytest.raises(GatewayError):
        asyncio.run(gateway.passkey_replacement_options({"email": PENDING}))


def test_accounts_without_a_passkey_have_nothing_to_replace() -> None:
    client, _ = _make_client()
    result = identify(client)
    assert result["step"] == "password"
    lost = post(client, "/auth/signin/passkey/lost")
    assert lost["step"] == "password"
    assert "lostPasskey" not in lost
    assert password(client)["step"] == "code"
    assert code(client)["step"] == "done"


def test_going_back_to_the_passkey_cancels_the_replacement() -> None:
    client = _passkey_account()
    post(client, "/auth/signin/passkey/lost")
    back = post(client, "/auth/signin/method", {"method": "passkey"})
    assert back["step"] == "passkey"
    options = post(client, "/auth/signin/passkey/options")["passkeyOptions"]
    post(
        client,
        "/auth/signin/passkey",
        {"credential": credential(options["challenge"], "webauthn.get", "cred-old")},
    )
    # The passkey worked after all: the code signs in, with no replacement offered.
    assert code(client)["step"] == "done"


def test_a_wrong_password_keeps_the_lost_passkey_path() -> None:
    client = _passkey_account()
    post(client, "/auth/signin/passkey/lost")
    wrong = password(client, "not-the-password")
    assert (wrong["error"], wrong["lostPasskey"]) == ("invalid_password", True)
    assert client.get("/auth/signin/state").json()["lostPasskey"] is True
    assert password(client, NEW_PASSWORD)["step"] == "code"
    assert code(client)["step"] == "replace_passkey"


def test_not_now_during_a_slow_replacement_is_refused() -> None:
    gateway = _ReplaceMock()
    client = _passkey_account(gateway)
    _to_replace_step(client)
    challenge = post(client, "/auth/signin/passkey/replace/options")["passkeyOptions"]["challenge"]
    gateway.replace_delay = 0.2
    late, skipped = _at_once(
        client,
        (
            0,
            "/auth/signin/passkey/replace",
            {"credential": credential(challenge, "webauthn.create", "cred-new")},
        ),
        (0.05, "/auth/signin/passkey/replace/skip", None),
    )
    # "Not now" must not sign the attempt in over a replacement that is waiting on the
    # provider: it is answered with the current step and the replacement finishes.
    assert skipped["step"] == "replace_passkey"
    assert late["step"] == "done"
