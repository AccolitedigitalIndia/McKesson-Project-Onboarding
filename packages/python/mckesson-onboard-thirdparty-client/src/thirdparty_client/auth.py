"""Authentication strategies. Each adds what the service needs to the request headers.

Implemented: none, basic and api key. OAuth client credentials and mutual TLS are not built yet
(D&B needs the first); a service that asks for them cannot be configured.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping

from thirdparty_client.errors import ThirdPartyConfigError
from thirdparty_client.secrets import SecretReader
from thirdparty_client.services import AuthType, ServiceConfig


def apply_auth(
    config: ServiceConfig, headers: dict[str, str], secrets: SecretReader | None
) -> None:
    """Add the credentials for `config` to `headers`, in place. Raises `ThirdPartyConfigError` when
    the credentials are missing; the message names what is missing, never a value."""
    if config.auth is AuthType.NONE:
        return
    if secrets is None or config.credentials_ref is None:
        raise ThirdPartyConfigError(f"{config.name}: needs credentials, no secret reader is set")
    found = secrets.get(config.credentials_ref)
    if config.auth is AuthType.BASIC:
        _require(config, found, "username", "password")
        token = base64.b64encode(f"{found['username']}:{found['password']}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    elif config.auth is AuthType.API_KEY:
        _require(config, found, "api_key")
        headers[config.api_key_header] = found["api_key"]


def _require(config: ServiceConfig, found: Mapping[str, str], *names: str) -> None:
    missing = [name for name in names if not found.get(name)]
    if missing:
        raise ThirdPartyConfigError(f"{config.name}: credentials are missing {', '.join(missing)}")
