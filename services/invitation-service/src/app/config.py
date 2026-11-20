"""Service settings, read from environment variables (and an optional `.env`).

`DATABASE_URL`, `OKTA_ORG_URL` and `OKTA_API_TOKEN` are required: a missing
value fails at startup (and in `alembic`, for the database URL), not on the
first request.
"""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Literal

from mckesson_db import UNASSIGNED_TENANT_UID
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.keyvault import load_okta_secrets


class DatabaseSettings(BaseSettings):
    """Just the database: what `alembic` needs, so migrations run without Okta credentials."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # SecretStr keeps secrets out of reprs, logs and tracebacks.
    database_url: SecretStr
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=5, ge=0)
    db_pool_timeout_seconds: float = Field(default=10.0, gt=0)
    db_connect_timeout_seconds: float = Field(default=5.0, gt=0)


class Settings(DatabaseSettings):
    service_name: str = "invitation-service"
    environment: str = "local"
    log_level: str = "info"
    log_format: Literal["json", "pretty"] = "json"

    # Okta management API. The dev org is https://integrator-7901579.okta.com;
    # the SSWS API token is never committed (see .env.example).
    okta_org_url: str
    okta_api_token: SecretStr
    okta_timeout_seconds: float = Field(default=10.0, gt=0)

    # Shared secret the calling BFF sends as `X-API-Key`. Optional so local
    # development works without it; set it in every deployed environment,
    # because this service triggers real emails.
    internal_api_key: SecretStr | None = None

    # Invited users are stored in onboard.user. Until the caller can say which customer a person
    # belongs to, they are parked on the placeholder `UNASSIGNED` external tenant (migration 0004).
    default_tenant_uid: uuid.UUID = UNASSIGNED_TENANT_UID

    @field_validator("okta_org_url")
    @classmethod
    def _okta_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value.startswith("https://"):
            raise ValueError("OKTA_ORG_URL must be an https:// URL")
        return value


@lru_cache
def get_settings() -> Settings:
    # Okta URL + token come only from Azure Key Vault (explicit init values win,
    # and a missing secret raises) -- never from the environment or `.env`.
    return Settings(**load_okta_secrets())  # type: ignore[arg-type]
