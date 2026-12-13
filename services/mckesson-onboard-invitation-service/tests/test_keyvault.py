"""The static-token (ssws) method reads exactly two secrets from Key Vault, with no env fallback."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from app import keyvault
from structlog.testing import capture_logs


class _FakeClient:
    def __init__(self, secrets: dict[str, str | None]) -> None:
        self.secrets = secrets
        self.reads: list[str] = []

    def get_secret(self, name: str) -> SimpleNamespace:
        self.reads.append(name)
        if name not in self.secrets:
            raise KeyError(name)
        return SimpleNamespace(value=self.secrets[name])


def _patch(monkeypatch: pytest.MonkeyPatch, secrets: dict[str, str | None]) -> _FakeClient:
    client = _FakeClient(secrets)
    monkeypatch.setattr(keyvault, "SecretClient", lambda **_: client)
    monkeypatch.setattr(keyvault, "DefaultAzureCredential", lambda: object())
    return client


def test_reads_only_the_two_named_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch(
        monkeypatch,
        {
            "BFF-EXT-OKTA-API-URL": "https://x.okta.com",
            "BFF-EXT-OKTA-API-TOKEN": "tok",
            "OTHER": "no",
        },
    )
    out = keyvault.load_okta_secrets("ssws", "https://vault.test")
    assert out == {"okta_org_url": "https://x.okta.com", "okta_api_token": "tok"}
    assert client.reads == ["BFF-EXT-OKTA-API-URL", "BFF-EXT-OKTA-API-TOKEN"]


def test_missing_or_empty_secret_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(
        monkeypatch, {"BFF-EXT-OKTA-API-URL": "https://x.okta.com", "BFF-EXT-OKTA-API-TOKEN": ""}
    )
    with pytest.raises(keyvault.KeyVaultError, match="BFF-EXT-OKTA-API-TOKEN"):
        keyvault.load_okta_secrets("ssws", "https://vault.test")


def test_each_read_is_logged_with_vault_name_and_duration_but_never_the_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch(monkeypatch, {"BFF-EXT-OKTA-PRIVATE-KEY": "-----BEGIN PRIVATE KEY-----SECRET"})

    with capture_logs() as logs:
        keyvault.load_okta_secrets("oauth", "https://kv-mckesson-onboard-qa.vault.azure.net")

    [entry] = [e for e in logs if e["event"] == "okta_secret_loaded"]
    assert entry["log_level"] == "info"
    assert entry["vault"] == "kv-mckesson-onboard-qa"
    assert entry["secret_name"] == "BFF-EXT-OKTA-PRIVATE-KEY"
    assert entry["outcome"] == "ok"
    assert isinstance(entry["duration_ms"], float)
    assert "SECRET" not in repr(logs)


def test_a_failed_read_is_logged_at_error_with_the_error_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch(monkeypatch, {})  # the secret does not exist: the fake raises KeyError

    with capture_logs() as logs, pytest.raises(keyvault.KeyVaultError):
        keyvault.load_okta_secrets("oauth", "https://kv-mckesson-onboard-qa.vault.azure.net")

    [entry] = [e for e in logs if e["event"] == "okta_secret_load_failed"]
    assert entry["log_level"] == "error"
    assert entry["secret_name"] == "BFF-EXT-OKTA-PRIVATE-KEY"
    assert entry["error_type"] == "KeyError"
    assert entry["outcome"] == "failed"


def test_an_empty_secret_is_logged_at_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, {"BFF-EXT-OKTA-PRIVATE-KEY": "  "})

    with capture_logs() as logs, pytest.raises(keyvault.KeyVaultError):
        keyvault.load_okta_secrets("oauth", "https://kv.vault.azure.net")

    [entry] = [e for e in logs if e["event"] == "okta_secret_load_failed"]
    assert entry["outcome"] == "empty" and entry["vault"] == "kv"
