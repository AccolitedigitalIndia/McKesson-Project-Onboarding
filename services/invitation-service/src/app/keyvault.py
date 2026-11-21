"""Azure Key Vault lookup for the Okta credentials (the only source for them).

Exactly two secrets are read, by name: `BFF-EXT-OKTA-API-URL` and
`BFF-EXT-OKTA-API-TOKEN`. The vault is never listed. There is no fallback to
environment variables or `.env`; a missing or empty secret is a startup error.
Secret values are never logged, only names.
"""

from __future__ import annotations

import os

from azure.identity import DefaultAzureCredential
from azure.keyvault.secrets import SecretClient

# Dev vault; override with KEY_VAULT_URL.
DEFAULT_VAULT_URL = "https://kv-mckesson-dev01.vault.azure.net"

# Key Vault secret name -> Settings field name.
OKTA_SECRETS: dict[str, str] = {
    "BFF-EXT-OKTA-API-URL": "okta_org_url",
    "BFF-EXT-OKTA-API-TOKEN": "okta_api_token",
}


class KeyVaultError(RuntimeError):
    """The Okta secrets could not be read from Key Vault."""


def load_okta_secrets(vault_url: str | None = None) -> dict[str, str]:
    vault_url = vault_url or os.environ.get("KEY_VAULT_URL", "").strip() or DEFAULT_VAULT_URL
    client = SecretClient(vault_url=vault_url, credential=DefaultAzureCredential())

    found: dict[str, str] = {}
    problems: list[str] = []
    for secret_name, field in OKTA_SECRETS.items():
        try:
            value = (client.get_secret(secret_name).value or "").strip()
        except Exception as exc:  # missing secret, 403, network...
            problems.append(f"{secret_name} ({type(exc).__name__})")
            continue
        if value:
            found[field] = value
        else:
            problems.append(f"{secret_name} (empty)")

    if problems:
        raise KeyVaultError(f"Key Vault {vault_url}: could not read {', '.join(problems)}")
    return found
