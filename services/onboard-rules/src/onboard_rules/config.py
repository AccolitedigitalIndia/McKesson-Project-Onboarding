"""Settings from environment variables. Nothing secret lives in code."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    # PostgreSQL, the database that holds the config schema, e.g.
    # postgresql+psycopg://user:pass@host:5432/onboard
    database_url: str
    seed_on_start: bool  # load the sample rules when the config schema has no rules yet
    seed_reviewer_email: str | None  # the approver of the sample rules (an active user)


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
    url = os.environ.get("ONBOARD_RULES_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. The rules are stored in the config schema of that database."
        )
    # the project uses psycopg 3; a bare postgresql:// would look for psycopg2
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return Settings(
        database_url=url,
        seed_on_start=_truthy(os.environ.get("ONBOARD_RULES_SEED_ON_START", "true")),
        seed_reviewer_email=os.environ.get("ONBOARD_RULES_SEED_REVIEWER_EMAIL") or None,
    )
