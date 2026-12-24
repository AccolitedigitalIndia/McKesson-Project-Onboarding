"""Service settings, read from environment variables (and an optional `.env`).

The one secret is `INTERNAL_API_KEY`: the key the customer API sends in `X-API-Key`. It is required
in every environment, a laptop included: without it the service does not start, because an open
scanner would let anything that can reach the port use it.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# A short key can be guessed.
MIN_KEY_LENGTH = 16
# The key committed in `.env.local` for a laptop. It is public, so no other environment may use it.
LOCAL_DEV_KEY = "local-dev-scan-key-not-a-secret"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "scan-service"
    # Unset means production (ADR-0007): a deployment that forgets it gets the strict rules.
    environment: str = "production"
    log_level: str = "info"
    log_format: Literal["json", "pretty"] = "json"
    enable_docs: bool = False

    # Who may call: the customer API, with this key in `X-API-Key`.
    internal_api_key: SecretStr | None = None

    # The ClamAV daemon (clamd). It has no login of its own: only this service talks to it, and
    # a NetworkPolicy lets nothing else reach it.
    clamd_host: str = "localhost"
    clamd_port: int = Field(default=3310, ge=1, le=65535)
    clamd_timeout_seconds: float = Field(default=30.0, gt=0)

    # Largest file accepted. Keep it at or above the upload limit an administrator can save
    # (50 MB), and below clamd's own `StreamMaxLength`.
    max_scan_bytes: int = Field(default=50 * 1024 * 1024, gt=0)

    @model_validator(mode="after")
    def _api_key_is_required(self) -> Settings:
        key = self.internal_api_key.get_secret_value().strip() if self.internal_api_key else ""
        if len(key) < MIN_KEY_LENGTH:
            raise ValueError(f"INTERNAL_API_KEY is required ({MIN_KEY_LENGTH} characters or more)")
        if key == LOCAL_DEV_KEY and self.environment.strip().lower() != "local":
            raise ValueError("INTERNAL_API_KEY is the public local development key")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
