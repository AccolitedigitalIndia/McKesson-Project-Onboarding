"""Azure Key Vault lookup for the Okta secret (the only source for it, outside the local shortcut).

Two ways to authenticate to the Okta Management API (`OKTA_AUTH_METHOD`):

* `oauth` (the default outside local development): an OAuth service app signed with a private key.
  Reads only `BFF-EXT-OKTA-PRIVATE-KEY`; the org URL, client id and optional key id are plain
  configuration (`OKTA_ORG_URL`, `OKTA_CLIENT_ID`, `OKTA_KEY_ID`), not secrets.
* `ssws` (the default in local/development/dev): a static API token. Reads `BFF-EXT-OKTA-API-URL`
  and `BFF-EXT-OKTA-API-TOKEN`.

Only those names are read; the vault is never listed. There is no fallback to environment
variables or `.env`; a missing or empty required secret is a startup error. Secret values are
never logged, only names.
"""

from __future__ import annotations

import os

from azure.identity import DefaultAzureCredential
from azure.keyvault.secrets import SecretClient

# Dev vault; override with KEY_VAULT_URL.
DEFAULT_VAULT_URL = "https://kv-mckesson-dev01.vault.azure.net"

# Environments where a static token is allowed and is the default method.
OPEN_ENVIRONMENTS = frozenset({"local", "development", "dev"})

# Key Vault secret name -> Settings field name, per method.
SSWS_SECRETS: dict[str, str] = {
    "BFF-EXT-OKTA-API-URL": "okta_org_url",
    "BFF-EXT-OKTA-API-TOKEN": "okta_api_token",
}
OAUTH_SECRETS: dict[str, str] = {"BFF-EXT-OKTA-PRIVATE-KEY": "okta_private_key"}
# Kept for callers that import the old name.
OKTA_SECRETS = SSWS_SECRETS


class KeyVaultError(RuntimeError):
    """The Okta secrets could not be read from Key Vault."""


def okta_auth_method() -> str:
    """`oauth` or `ssws`: OKTA_AUTH_METHOD, else ssws in local development and oauth elsewhere."""
    method = os.environ.get("OKTA_AUTH_METHOD", "").strip().lower()
    if method in ("oauth", "ssws"):
        return method
    if method:
        raise KeyVaultError("OKTA_AUTH_METHOD must be 'oauth' or 'ssws'")
    environment = os.environ.get("ENVIRONMENT", "production").strip().lower() or "production"
    return "ssws" if environment in OPEN_ENVIRONMENTS else "oauth"


def load_okta_secrets(vault_url: str | None = None, method: str | None = None) -> dict[str, str]:
    """Read the secrets for `method` (default: `okta_auth_method()`) from Key Vault."""
    vault_url = vault_url or os.environ.get("KEY_VAULT_URL", "").strip() or DEFAULT_VAULT_URL
    client = SecretClient(vault_url=vault_url, credential=DefaultAzureCredential())
    oauth = (method or okta_auth_method()) == "oauth"

    found: dict[str, str] = {}
    problems: list[str] = []
    for secret_name, field in (OAUTH_SECRETS if oauth else SSWS_SECRETS).items():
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
