"""Settings from environment variables.

Outside ``ENVIRONMENT=local`` (an unset ENVIRONMENT counts as production) the server refuses to
start without the per-person credentials its MCP clients must present and without its own key
for the rule service,
and refuses the local-dev default actor.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache

MIN_SECRET_LENGTH = 24


@dataclass(frozen=True)
class Settings:
    rule_service_url: str  # onboard-rules
    # fact catalog; onboard-rules serves GET /catalog until it is split out
    catalog_service_url: str
    timeout_s: float
    allowed_hosts: tuple[str, ...]  # extra Host values accepted (DNS-rebinding protection)
    environment: str = ""  # "local" relaxes the checks below; anything else (unset too) is deployed
    # The key this server presents to onboard-rules (X-Service-Token). Empty means every call to
    # the rule service is refused here, before it is sent: never an unauthenticated call.
    service_key: str = ""
    catalog_service_key: str = ""  # same, for a catalog service that is not the rule service
    # What an MCP client must present as `Authorization: Bearer <credential>`. Deployed, each
    # credential belongs to ONE person (``client_tokens``: credential -> user uid): the server takes
    # the actor from the credential and ignores any X-Actor-Uid, so holding a credential never lets
    # you act as someone else. Revoke a person by removing their entry.
    client_tokens: Mapping[str, uuid.UUID] = field(default_factory=dict)
    # LOCAL ONLY: one shared secret for every client (the actor then comes from the X-Actor-Uid
    # header, so it proves "an allowed client", not which person). Refused outside local.
    client_token: str = ""
    # LOCAL ONLY: the user uid used when a caller sends no X-Actor-Uid header. Refused elsewhere.
    default_actor: uuid.UUID | None = None

    @property
    def is_local(self) -> bool:
        return self.environment == "local"


def _csv(v: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in v.split(",") if x.strip())


def _secret(name: str, *, required: bool) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        if required:
            raise RuntimeError(f"{name} is required unless ENVIRONMENT=local")
        return ""
    if len(value) < MIN_SECRET_LENGTH:
        raise RuntimeError(f"{name} must be at least {MIN_SECRET_LENGTH} characters")
    return value


def _client_tokens(raw: str) -> dict[str, uuid.UUID]:
    """``ONBOARD_MCP_CLIENT_TOKENS``: a JSON object, credential -> the person's user uid."""
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise RuntimeError("ONBOARD_MCP_CLIENT_TOKENS must be a JSON object") from None
    if not isinstance(data, dict):
        raise RuntimeError(  # noqa: TRY004  (a config error, whatever the type)
            "ONBOARD_MCP_CLIENT_TOKENS must be a JSON object"
        )
    tokens: dict[str, uuid.UUID] = {}
    for credential, uid in data.items():
        if not isinstance(credential, str) or len(credential) < MIN_SECRET_LENGTH:
            raise RuntimeError(
                f"ONBOARD_MCP_CLIENT_TOKENS: every credential must have at least "
                f"{MIN_SECRET_LENGTH} characters"
            )
        try:
            tokens[credential] = uuid.UUID(str(uid))
        except ValueError:
            raise RuntimeError(
                "ONBOARD_MCP_CLIENT_TOKENS: every value must be a user uid"
            ) from None
    if len(set(tokens.values())) != len(tokens):
        raise RuntimeError("ONBOARD_MCP_CLIENT_TOKENS: one person has two credentials")
    return tokens


@lru_cache
def get_settings() -> Settings:
    environment = os.environ.get("ENVIRONMENT", "").strip().lower()
    local = environment == "local"
    rules = os.environ.get("ONBOARD_MCP_RULE_SERVICE_URL", "http://127.0.0.1:8006")
    catalog = os.environ.get("ONBOARD_MCP_CATALOG_SERVICE_URL", "") or rules
    service_key = _secret("ONBOARD_MCP_SERVICE_KEY", required=not local)
    catalog_key = _secret("ONBOARD_MCP_CATALOG_SERVICE_KEY", required=False)
    if not catalog_key and catalog.rstrip("/") == rules.rstrip("/"):
        catalog_key = service_key  # the rule service serves the catalog: same key
    raw_actor = os.environ.get("ONBOARD_MCP_DEFAULT_ACTOR", "").strip()
    default_actor: uuid.UUID | None = None
    if raw_actor:
        if not local:
            raise RuntimeError("ONBOARD_MCP_DEFAULT_ACTOR is allowed only with ENVIRONMENT=local")
        try:
            default_actor = uuid.UUID(raw_actor)
        except ValueError:
            raise RuntimeError("ONBOARD_MCP_DEFAULT_ACTOR must be a user uid") from None
    client_tokens = _client_tokens(os.environ.get("ONBOARD_MCP_CLIENT_TOKENS", ""))
    shared = _secret("ONBOARD_MCP_CLIENT_TOKEN", required=False)
    if shared and client_tokens:
        raise RuntimeError(
            "ONBOARD_MCP_CLIENT_TOKEN and ONBOARD_MCP_CLIENT_TOKENS are both set: use one "
            "(a shared secret would let anyone name any actor)"
        )
    if not local:
        if shared:
            raise RuntimeError(
                "ONBOARD_MCP_CLIENT_TOKEN (one secret for everyone) is allowed only with "
                "ENVIRONMENT=local: give each person a credential in ONBOARD_MCP_CLIENT_TOKENS"
            )
        if not client_tokens:
            raise RuntimeError("ONBOARD_MCP_CLIENT_TOKENS is required unless ENVIRONMENT=local")
    return Settings(
        rule_service_url=rules,
        catalog_service_url=catalog,
        timeout_s=float(os.environ.get("ONBOARD_MCP_TIMEOUT", "10")),
        allowed_hosts=_csv(os.environ.get("ONBOARD_MCP_ALLOWED_HOSTS", "")),
        environment=environment,
        service_key=service_key,
        catalog_service_key=catalog_key,
        client_tokens=client_tokens,
        client_token=shared,
        default_actor=default_actor,
    )
