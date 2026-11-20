"""Settings read from the environment. The service refuses to start without a database."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    pool_size: int = 5


def get_settings() -> Settings:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is required")
    raw_pool = os.environ.get("DB_POOL_SIZE", "5")
    try:
        pool_size = int(raw_pool)
    except ValueError:
        raise RuntimeError("DB_POOL_SIZE must be a whole number") from None
    return Settings(database_url=url, pool_size=pool_size)
