"""Settings from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    rule_service_url: str  # onboard-rules
    catalog_service_url: str  # fact catalog; onboard-rules serves GET /catalog until it is split out
    timeout_s: float
    default_actor: str  # used when the caller sends no X-Actor header (local dev); "" = none
    default_role: str
    allowed_hosts: tuple[str, ...]  # extra Host values accepted (DNS-rebinding protection)


def _csv(v: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in v.split(",") if x.strip())


@lru_cache
def get_settings() -> Settings:
    rules = os.environ.get("ONBOARD_MCP_RULE_SERVICE_URL", "http://127.0.0.1:8006")
    return Settings(
        rule_service_url=rules,
        catalog_service_url=os.environ.get("ONBOARD_MCP_CATALOG_SERVICE_URL", rules),
        timeout_s=float(os.environ.get("ONBOARD_MCP_TIMEOUT", "10")),
        default_actor=os.environ.get("ONBOARD_MCP_DEFAULT_ACTOR", ""),
        default_role=os.environ.get("ONBOARD_MCP_DEFAULT_ROLE", "author"),
        allowed_hosts=_csv(os.environ.get("ONBOARD_MCP_ALLOWED_HOSTS", "")),
    )
