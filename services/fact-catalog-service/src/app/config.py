"""Service settings, read from environment variables (and an optional `.env`).

`DATABASE_URL` is required: unlike `apps/bff-customer`, a service built from
this blueprint owns its data and has no in-memory fallback. A missing URL fails
at startup (and in `alembic`), not on the first request.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "fact-catalog-service"
    environment: str = "local"
    log_level: str = "info"
    log_format: Literal["json", "pretty"] = "json"

    # SecretStr keeps the password out of reprs, logs and tracebacks.
    database_url: SecretStr
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=5, ge=0)
    db_pool_timeout_seconds: float = Field(default=10.0, gt=0)
    # Bounds both the TCP connect and the /health probe, so a dead or
    # unreachable database turns into a fast 503 rather than a hung probe.
    db_connect_timeout_seconds: float = Field(default=5.0, gt=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # database_url comes from the environment
