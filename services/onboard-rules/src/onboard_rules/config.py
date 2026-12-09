"""Settings from environment variables. Nothing secret lives in code."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    # PostgreSQL in real environments, e.g. postgresql+psycopg://user:pass@host:5432/onboard_rules
    # Falls back to a local SQLite file so the service runs with zero setup.
    database_url: str
    seed_on_start: bool  # load the sample rules when the database is empty


def _truthy(v: str) -> bool:
    return v.strip().lower() in {"1", "true", "yes", "on"}


def _load_dotenv() -> None:
    """Read KEY=VALUE lines from the service's .env; real environment variables win."""
    env = SERVICE_ROOT / ".env"
    if not env.is_file():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        key, sep, val = line.strip().partition("=")
        if sep and key and not key.startswith("#"):
            os.environ.setdefault(key.strip(), val.strip().strip("\"'"))


@lru_cache
def get_settings() -> Settings:
    _load_dotenv()
    url = (
        os.environ.get("ONBOARD_RULES_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or f"sqlite:///{SERVICE_ROOT / 'onboard_rules.db'}"
    )
    # the project uses psycopg 3; a bare postgresql:// would look for psycopg2
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    # The sample rules are pre-approved under an arbitrary internal user, so they are loaded only on
    # a developer's machine (ENVIRONMENT=local; an unset value counts as production, ADR-0007).
    local = os.environ.get("ENVIRONMENT", "").strip().lower() == "local"
    return Settings(
        database_url=url,
        seed_on_start=local and _truthy(os.environ.get("ONBOARD_RULES_SEED_ON_START", "true")),
    )
