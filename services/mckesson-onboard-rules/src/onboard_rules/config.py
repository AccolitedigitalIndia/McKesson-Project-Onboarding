"""Settings from environment variables. Nothing secret lives in code.

The service refuses to start without a database, and (outside ``ENVIRONMENT=local``) without a key
per calling service: it has no sign-in of its own, so the keys and the permissions in the database
are what stand between it and the network. An unset ENVIRONMENT counts as production (ADR-0007).
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .callers import KNOWN_CALLERS

SERVICE_ROOT = Path(__file__).resolve().parents[2]
MIN_TOKEN_LENGTH = 24


@dataclass(frozen=True)
class Settings:
    # Psycopg (sync) URL, e.g. postgresql+psycopg://user:pass@host:5432/db
    database_url: str
    # The same database in the libpq form, for the async engine that reads permissions.
    raw_database_url: str
    environment: str = ""
    seed_on_start: bool = False  # load the sample rules when the database is empty
    # One key per calling service (``onboard_rules.callers``); the caller sends its own in
    # X-Service-Token and the key says who is calling. Empty (only allowed with
    # ENVIRONMENT=local) means every call to a non-public route is refused: never an allow.
    service_tokens: Mapping[str, str] = field(default_factory=dict)
    enable_docs: bool = False

    @property
    def is_local(self) -> bool:
        return self.environment == "local"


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


def parse_service_tokens(raw: str, *, required: bool) -> dict[str, str]:
    """``{"onboard-mcp": "<key>"}``: a key per calling service. Raises when ``required`` and the
    value is missing or malformed; with ``required`` false an empty value gives no keys (every
    call is then refused), but a malformed one still raises."""
    problem = (
        "ONBOARD_RULES_TOKENS must be a JSON object of calling service -> its own key "
        f'(for example {{"onboard-mcp": "<{MIN_TOKEN_LENGTH}+ characters>"}})'
    )
    if not raw.strip():
        if required:
            raise RuntimeError(problem)
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        raise RuntimeError(problem) from None
    if not isinstance(parsed, dict) or not parsed:
        raise RuntimeError(problem)
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in parsed.items()):
        raise RuntimeError(problem)
    tokens = {k: v.strip() for k, v in parsed.items()}
    for name, key in tokens.items():
        if name not in KNOWN_CALLERS:
            raise RuntimeError(
                f"ONBOARD_RULES_TOKENS names an unknown caller {name!r} "
                f"(known: {', '.join(sorted(KNOWN_CALLERS))})"
            )
        if len(key) < MIN_TOKEN_LENGTH:
            raise RuntimeError(
                f"ONBOARD_RULES_TOKENS: the key of {name!r} must be at least "
                f"{MIN_TOKEN_LENGTH} characters"
            )
    return tokens


@lru_cache
def get_settings() -> Settings:
    _load_dotenv()
    # Unset (or blank) ENVIRONMENT counts as production.
    environment = os.environ.get("ENVIRONMENT", "").strip().lower()
    local = environment == "local"
    raw = (
        os.environ.get("ONBOARD_RULES_DATABASE_URL") or os.environ.get("DATABASE_URL") or ""
    ).strip()
    if not raw:
        raise RuntimeError("DATABASE_URL (or ONBOARD_RULES_DATABASE_URL) is required")
    if not raw.startswith(("postgres://", "postgresql://", "postgresql+")):
        raise RuntimeError("DATABASE_URL must be a PostgreSQL URL (there is no SQLite fallback)")
    # the project uses psycopg 3 here; a bare postgresql:// would look for psycopg2
    url = raw
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix) :]
            break
    docs = _truthy(os.environ.get("ONBOARD_RULES_ENABLE_DOCS", "false"))
    if docs and not local:
        raise RuntimeError("ONBOARD_RULES_ENABLE_DOCS=true is allowed only with ENVIRONMENT=local")
    return Settings(
        database_url=url,
        raw_database_url=raw,
        environment=environment,
        seed_on_start=_truthy(os.environ.get("ONBOARD_RULES_SEED_ON_START", "false")) and local,
        service_tokens=parse_service_tokens(
            os.environ.get("ONBOARD_RULES_TOKENS", ""), required=not local
        ),
        enable_docs=docs,
    )
