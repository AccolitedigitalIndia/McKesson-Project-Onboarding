"""Settings from environment variables.

Outside ``ENVIRONMENT=local`` (an unset ENVIRONMENT counts as production) the server refuses to
start without the secret its MCP clients must present and without its own key for the rule service,
and refuses the local-dev default actor.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from functools import lru_cache

MIN_SECRET_LENGTH = 24


@dataclass(frozen=True)
class Settings:
    rule_service_url: str  # onboard-rules
    catalog_service_url: str  # fact catalog; onboard-rules serves GET /catalog until it is split out
    timeout_s: float
    allowed_hosts: tuple[str, ...]  # extra Host values accepted (DNS-rebinding protection)
    environment: str = ""  # "local" relaxes the checks below; anything else (unset too) is deployed
    # The key this server presents to onboard-rules (X-Service-Token). Empty means every call to
    # the rule service is refused here, before it is sent: never an unauthenticated call.
    service_key: str = ""
    catalog_service_key: str = ""  # same, for a catalog service that is not the rule service
    # What an MCP client must present as `Authorization: Bearer <secret>`. Empty is allowed only
    # locally (then there is no check). INTERIM: one shared secret until the identity provider is
    # chosen, so it proves "an allowed client", not which person.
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
    return Settings(
        rule_service_url=rules,
        catalog_service_url=catalog,
        timeout_s=float(os.environ.get("ONBOARD_MCP_TIMEOUT", "10")),
        allowed_hosts=_csv(os.environ.get("ONBOARD_MCP_ALLOWED_HOSTS", "")),
        environment=environment,
        service_key=service_key,
        catalog_service_key=catalog_key,
        client_token=_secret("ONBOARD_MCP_CLIENT_TOKEN", required=not local),
        default_actor=default_actor,
    )
