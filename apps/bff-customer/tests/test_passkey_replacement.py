"""PasskeyReplacer: the order of the Okta calls, the failure outcomes."""

from __future__ import annotations

import base64
from typing import Any

import pytest
from app.signin.gateway import GatewayError
from app.signin.passkey_replacement import PasskeyReplacer
from okta_client import OktaError, WebAuthnEnrolment, WebAuthnFactor

CRED = {
    "id": "x",
    "response": {
        "attestationObject": base64.urlsafe_b64encode(b"\xfb\xffattestation").decode().rstrip("="),
        "clientDataJSON": base64.urlsafe_b64encode(b'{"type":"webauthn.create"}').decode(),
    },
}


class FakeClient:
    def __init__(self, factors: list[WebAuthnFactor] | None = None) -> None:
        self.factors = factors or []
        self.calls: list[tuple[str, str]] = []
        self.fail: dict[str, OktaError] = {}
        self.activated: dict[str, str] = {}

    def _maybe_fail(self, name: str) -> None:
        if name in self.fail:
            raise self.fail[name]

    async def list_webauthn_factors(self, user_id: str) -> list[WebAuthnFactor]:
        self.calls.append(("list", user_id))
        self._maybe_fail("list")
        return list(self.factors)

    async def start_webauthn_enrolment(self, user_id: str) -> WebAuthnEnrolment:
        self.calls.append(("start", user_id))
        self._maybe_fail("start")
        return WebAuthnEnrolment(factor_id="new1", creation_options={"challenge": "c"})

    async def activate_webauthn_enrolment(
        self, user_id: str, factor_id: str, *, attestation: str, client_data: str
    ) -> None:
        self.calls.append(("activate", factor_id))
        self._maybe_fail("activate")
        self.activated = {"attestation": attestation, "client_data": client_data}
        # After activation the new passkey shows up as an active factor.
        self.factors.append(WebAuthnFactor(id=factor_id, status="ACTIVE", credential_id="cred-new"))

    async def delete_factor(self, user_id: str, factor_id: str) -> None:
        self.calls.append(("delete", factor_id))
        self._maybe_fail(f"delete:{factor_id}")
        self.factors = [f for f in self.factors if f.id != factor_id]


def make(client: FakeClient) -> PasskeyReplacer:
    return PasskeyReplacer(client)  # type: ignore[arg-type]


OLD = WebAuthnFactor(id="old1", status="ACTIVE", credential_id="cred-old1")
OLD2 = WebAuthnFactor(id="old2", status="ACTIVE", credential_id=None)


async def replace(r: PasskeyReplacer) -> list[str]:
    return await r.replace("00u1", "new1", CRED, email_fp="fp")


async def test_start_returns_options_and_drops_unfinished_enrolments() -> None:
    stale = WebAuthnFactor(id="stale", status="PENDING_ACTIVATION", credential_id=None)
    client = FakeClient([OLD, stale])
    replacer = make(client)

    factor_id, options = await replacer.start("00u1")

    assert (factor_id, options) == ("new1", {"challenge": "c", "excludeCredentials": []})
    assert ("delete", "stale") in client.calls
    assert ("delete", "old1") not in client.calls  # an active passkey is never touched here
    assert client.calls.index(("delete", "stale")) < client.calls.index(("start", "00u1"))


async def test_start_adds_the_configured_relying_party_id() -> None:
    client = FakeClient()
    replacer = PasskeyReplacer(client, rp_id="mck.dev-bounteous.com")  # type: ignore[arg-type]

    _, options = await replacer.start("00u1")

    assert options["rp"] == {"id": "mck.dev-bounteous.com"}
    assert options["challenge"] == "c"  # the rest is Okta's, untouched


async def test_start_does_not_exclude_the_passkeys_about_to_be_replaced() -> None:
    class WithExclude(FakeClient):
        async def start_webauthn_enrolment(self, user_id: str) -> WebAuthnEnrolment:
            return WebAuthnEnrolment(
                factor_id="new1",
                creation_options={"challenge": "c", "excludeCredentials": [{"id": "old"}]},
            )

    replacer = make(WithExclude([OLD]))

    _, options = await replacer.start("00u1")

    assert options["excludeCredentials"] == []
    assert options["challenge"] == "c"


async def test_start_failure_is_a_gateway_error() -> None:
    client = FakeClient()
    client.fail["start"] = OktaError("boom", status_code=500)
    replacer = make(client)
    with pytest.raises(GatewayError):
        await replacer.start("00u1")


async def test_replace_enrols_first_then_removes_every_other_passkey() -> None:
    client = FakeClient([OLD, OLD2])
    replacer = make(client)

    removed = await replace(replacer)

    names = [c[0] for c in client.calls]
    assert names.index("activate") < names.index("delete")  # enrol first, remove second
    assert sorted(removed) == ["cred-old1", "old2"]  # credential id, else the factor id
    assert [f.id for f in client.factors] == ["new1"]  # only the new one is left


async def test_replace_sends_standard_base64_to_okta() -> None:
    client = FakeClient()
    replacer = make(client)

    await replace(replacer)

    for value in client.activated.values():
        assert base64.b64decode(value, validate=True)  # padded standard base64, no - or _
    assert base64.b64decode(client.activated["attestation"]) == b"\xfb\xffattestation"


async def test_activation_refused_removes_nothing() -> None:
    client = FakeClient([OLD])
    client.fail["activate"] = OktaError("bad attestation", status_code=400)
    replacer = make(client)

    with pytest.raises(GatewayError):
        await replace(replacer)

    assert ("delete", "old1") not in client.calls
    assert [f.id for f in client.factors] == ["old1"]  # the account keeps its passkey


async def test_partial_removal_keeps_the_new_passkey_and_fails_the_step() -> None:
    client = FakeClient([OLD, OLD2])
    client.fail["delete:old2"] = OktaError("rate limited", status_code=429)
    replacer = make(client)

    with pytest.raises(GatewayError):
        await replace(replacer)

    ids = {f.id for f in client.factors}
    assert "new1" in ids  # never left with none
    assert "old2" in ids


@pytest.mark.parametrize(
    "credential",
    [{}, {"response": "x"}, {"response": {"attestationObject": "AA"}}],
)
async def test_malformed_credential_is_refused_before_okta(credential: dict[str, Any]) -> None:
    client = FakeClient([OLD])
    replacer = make(client)

    with pytest.raises(GatewayError):
        await replacer.replace("00u1", "new1", credential, email_fp="f")

    assert client.calls == []


async def test_a_retry_after_a_partial_removal_finishes_the_cleanup() -> None:
    client = FakeClient([OLD, OLD2])
    client.fail["delete:old2"] = OktaError("rate limited", status_code=429)
    replacer = make(client)
    with pytest.raises(GatewayError):
        await replace(replacer)
    assert {f.id for f in client.factors} == {"new1", "old2"}  # new one active, old2 left

    # The retry reuses the same pending enrolment. Okta now refuses to activate it a second time
    # (it is already active), which must not stop the old passkeys from being removed.
    del client.fail["delete:old2"]
    client.fail["activate"] = OktaError("already active", status_code=400)
    removed = await replace(replacer)

    assert removed == ["old2"]
    assert [f.id for f in client.factors] == ["new1"]  # only the new passkey is left


async def test_activation_refused_for_a_factor_that_is_not_active_still_fails() -> None:
    client = FakeClient([OLD])
    client.fail["activate"] = OktaError("bad attestation", status_code=400)
    replacer = make(client)

    with pytest.raises(GatewayError):
        await replace(replacer)

    assert ("delete", "old1") not in client.calls
    assert [f.id for f in client.factors] == ["old1"]


async def test_activation_refused_and_okta_unreadable_fails_and_removes_nothing() -> None:
    client = FakeClient([OLD])
    client.fail["activate"] = OktaError("boom", status_code=500)
    client.fail["list"] = OktaError("down", status_code=503)
    replacer = make(client)

    with pytest.raises(GatewayError):
        await replace(replacer)

    assert not any(name == "delete" for name, _ in client.calls)


def _admin_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OKTA_ADMIN_ORG_URL", "https://x.okta.com")
    monkeypatch.setenv("OKTA_ADMIN_CLIENT_ID", "0oaADMIN")
    monkeypatch.setenv("OKTA_ADMIN_PRIVATE_KEY", "PEM")


def test_the_admin_app_has_dpop_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.signin.passkey_replacement import load_admin_settings

    _admin_env(monkeypatch)
    monkeypatch.delenv("OKTA_ADMIN_DPOP_ENABLED", raising=False)

    settings = load_admin_settings()

    assert settings is not None and settings.dpop is False


def test_okta_admin_dpop_enabled_switches_dpop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.signin.passkey_replacement import load_admin_settings

    _admin_env(monkeypatch)
    monkeypatch.setenv("OKTA_ADMIN_DPOP_ENABLED", "true")

    settings = load_admin_settings()

    assert settings is not None and settings.dpop is True
