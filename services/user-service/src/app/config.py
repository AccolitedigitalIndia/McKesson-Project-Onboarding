"""Settings read from the environment. The service refuses to start without a database."""

from __future__ import annotations

import os
from dataclasses import dataclass

MIN_TOKEN_LENGTH = 24


@dataclass(frozen=True)
class Settings:
    database_url: str
    pool_size: int = 5
    # Shared secret the BFF sends in X-Service-Token. get_settings() always sets it; only code that
    # builds Settings by hand (tests) can leave it None, which turns the check off.
    service_token: str | None = None


def get_settings() -> Settings:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is required")
    raw_pool = os.environ.get("DB_POOL_SIZE", "5")
    try:
        pool_size = int(raw_pool)
    except ValueError:
        raise RuntimeError("DB_POOL_SIZE must be a whole number") from None
    token = os.environ.get("USER_SERVICE_TOKEN", "").strip()
    if len(token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(
            f"USER_SERVICE_TOKEN is required (at least {MIN_TOKEN_LENGTH} characters): "
            "the service has no sign-in of its own and refuses to start unprotected"
        )
    return Settings(database_url=url, pool_size=pool_size, service_token=token)
