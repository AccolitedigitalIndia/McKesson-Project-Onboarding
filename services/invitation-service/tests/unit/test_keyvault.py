"""The static-token (ssws) method reads exactly two secrets from Key Vault, with no env fallback."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from app import keyvault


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
    out = keyvault.load_okta_secrets("https://vault.test", method="ssws")
    assert out == {"okta_org_url": "https://x.okta.com", "okta_api_token": "tok"}
    assert client.reads == ["BFF-EXT-OKTA-API-URL", "BFF-EXT-OKTA-API-TOKEN"]


def test_missing_or_empty_secret_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(
        monkeypatch, {"BFF-EXT-OKTA-API-URL": "https://x.okta.com", "BFF-EXT-OKTA-API-TOKEN": ""}
    )
    with pytest.raises(keyvault.KeyVaultError, match="BFF-EXT-OKTA-API-TOKEN"):
        keyvault.load_okta_secrets("https://vault.test", method="ssws")
