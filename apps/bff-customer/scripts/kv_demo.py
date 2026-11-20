"""Demo: `az login` -> Key Vault token -> secrets copied into os.environ.

Run `az login` first, then:
    pip install azure-identity azure-keyvault-secrets
    python scripts/kv_demo.py

Secret VALUES are never printed, only names and lengths.
"""

import os
import sys

from azure.core.exceptions import HttpResponseError
from azure.identity import AzureCliCredential
from azure.keyvault.secrets import SecretClient

VAULT_URL = os.environ.get("KEY_VAULT_URL", "https://kv-mckesson-dev01.vault.azure.net")


def main() -> int:
    # Step 1: ask the Azure CLI for a short-lived Key Vault token (uses your `az login`).
    credential = AzureCliCredential()
    token = credential.get_token("https://vault.azure.net/.default")
    print(f"[1] Got CLI token, expires at epoch {token.expires_on}")

    # Step 2: call the vault with that token.
    client = SecretClient(vault_url=VAULT_URL, credential=credential)
    loaded = 0
    try:
        for props in client.list_properties_of_secrets():
            if not props.enabled:
                continue
            value = client.get_secret(props.name).value or ""
            # Key Vault names use '-', env vars use '_'.
            env_name = props.name.replace("-", "_").upper()
            os.environ[env_name] = value
            print(f"[2] {props.name} -> ${env_name} ({len(value)} chars)")
            loaded += 1
    except HttpResponseError as e:
        # 403 with "Client address is not authorized" = firewall; "does not have secrets
        # list/get permission" = RBAC (needs Key Vault Secrets User).
        print(f"[!] Vault rejected the request: {e.status_code} {e.message}")
        return 1

    print(f"[3] Loaded {loaded} secret(s) into this process's environment")
    return 0


if __name__ == "__main__":
    sys.exit(main())
