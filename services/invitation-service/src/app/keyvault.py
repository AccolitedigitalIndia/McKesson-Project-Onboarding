"""Azure Key Vault lookup for the Okta secret (the only source for it, outside the local shortcut).

Two ways to authenticate to the Okta Management API, chosen by `app.config.get_settings` (OAuth
when `OKTA_CLIENT_ID` is set or ENVIRONMENT is not local, else SSWS):

* `oauth` (deployed): an OAuth service app signed with a private key.
  Reads only `BFF-EXT-OKTA-PRIVATE-KEY`; the org URL, client id and optional key id are plain
  configuration (`OKTA_ORG_URL`, `OKTA_CLIENT_ID`, `OKTA_KEY_ID`), not secrets.
* `ssws` (local only; dev and development are deployed environments): a static API token.
  Reads `BFF-EXT-OKTA-API-URL` and `BFF-EXT-OKTA-API-TOKEN`.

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

# Environments where a static token (or a credential in an environment variable, skipping Key
# Vault) is allowed and is the default method: a laptop only. "dev" and "development" are deployed.
OPEN_ENVIRONMENTS = frozenset({"local"})

# Key Vault secret name -> Settings field name, per method.
SSWS_SECRETS: dict[str, str] = {
    "BFF-EXT-OKTA-API-URL": "okta_org_url",
    "BFF-EXT-OKTA-API-TOKEN": "okta_api_token",
}
OAUTH_SECRETS: dict[str, str] = {"BFF-EXT-OKTA-PRIVATE-KEY": "okta_private_key"}


class KeyVaultError(RuntimeError):
    """The Okta secrets could not be read from Key Vault."""


def load_okta_secrets(method: str, vault_url: str | None = None) -> dict[str, str]:
    """Read the secrets for `method` (`oauth` or `ssws`) from Key Vault.

    The caller decides the method (see `app.config.get_settings`); it is never guessed here.
    """
    if method not in ("oauth", "ssws"):
        raise KeyVaultError("the Okta auth method must be 'oauth' or 'ssws'")
    vault_url = vault_url or os.environ.get("KEY_VAULT_URL", "").strip() or DEFAULT_VAULT_URL
    client = SecretClient(vault_url=vault_url, credential=DefaultAzureCredential())
    oauth = method == "oauth"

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
