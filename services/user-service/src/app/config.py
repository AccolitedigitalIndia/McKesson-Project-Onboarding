"""Settings read from the environment. The service refuses to start without a database."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass

from app.callers import KNOWN_CALLERS

MIN_TOKEN_LENGTH = 24


@dataclass(frozen=True)
class Settings:
    database_url: str
    # One key per calling service (name -> key), sent in X-Service-Token: the key says who is
    # calling, and a route admits only the callers it names. Required, each at least
    # MIN_TOKEN_LENGTH characters and different from the others: Settings cannot be built without
    # them, so the service never runs unprotected.
    service_tokens: Mapping[str, str]
    pool_size: int = 5
    # The public keys (key id -> PEM) that verify the service tokens a BFF signs for a signed-in
    # user. No route is called for a user yet, so none are needed; with none configured every user
    # token is refused (fail closed).
    service_token_public_keys: Mapping[str, str] | None = None
    # Serve /docs, /redoc and /openapi.json. They sit outside the guard, so off unless asked for.
    enable_docs: bool = False
    # Default inactivity window in days for GET /users/inactive when the caller sends no ``days``.
    # None means no default: the caller must then say how many days (INACTIVE_USER_DAYS to set it).
    inactive_user_days: int | None = None

    def __post_init__(self) -> None:
        days = self.inactive_user_days
        if days is not None and (isinstance(days, bool) or not isinstance(days, int) or days < 1):
            raise RuntimeError("INACTIVE_USER_DAYS must be a whole number of at least 1")
        tokens = self.service_tokens
        if not isinstance(tokens, Mapping) or not tokens:
            raise RuntimeError(
                "USER_SERVICE_TOKENS needs at least one caller's key: the service has no "
                "sign-in of its own and refuses to start unprotected"
            )
        for name, key in tokens.items():
            if name not in KNOWN_CALLERS:
                # A typo would silently lock that service out: stop at start-up instead.
                raise RuntimeError(
                    f"USER_SERVICE_TOKENS names an unknown caller {name!r} "
                    f"(known: {', '.join(sorted(KNOWN_CALLERS))})"
                )
            if not isinstance(key, str) or len(key) < MIN_TOKEN_LENGTH:
                raise RuntimeError(
                    f"USER_SERVICE_TOKENS: the key of {name!r} must be at least "
                    f"{MIN_TOKEN_LENGTH} characters"
                )
        if len(set(tokens.values())) != len(tokens):
            # The key is the only thing that says who is calling.
            raise RuntimeError("USER_SERVICE_TOKENS: two callers have the same key")


def _service_tokens(raw: str) -> dict[str, str]:
    """``{"bff-internal": "<key>", "invitation-service": "<key>", ...}``: a key per calling service.
    Each caller sends its own key as its ``USER_SERVICE_TOKEN``."""
    problem = (
        "USER_SERVICE_TOKENS is required: a JSON object of calling service -> its own key "
        '(for example {"bff-internal": "<key>", "invitation-service": "<key>"}). The single '
        "shared USER_SERVICE_TOKEN is no longer read by this service"
    )
    try:
        parsed = json.loads(raw) if raw.strip() else None
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict) or not parsed:
        raise RuntimeError(problem)
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in parsed.items()):
        raise RuntimeError(problem)
    return {k: v.strip() for k, v in parsed.items()}


def get_settings() -> Settings:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is required")
    raw_pool = os.environ.get("DB_POOL_SIZE", "5")
    try:
        pool_size = int(raw_pool)
    except ValueError:
        raise RuntimeError("DB_POOL_SIZE must be a whole number") from None
    service_tokens = _service_tokens(os.environ.get("USER_SERVICE_TOKENS", ""))

    public_keys: dict[str, str] | None = None
    raw_keys = os.environ.get("SERVICE_TOKEN_PUBLIC_KEYS", "").strip()
    if raw_keys:
        try:
            parsed = json.loads(raw_keys)
        except ValueError:
            parsed = None
        if not isinstance(parsed, dict) or not parsed:
            raise RuntimeError(
                "SERVICE_TOKEN_PUBLIC_KEYS must be a JSON object of key id -> PEM public key"
            )
        public_keys = {str(k): str(v).replace("\\n", "\n") for k, v in parsed.items()}
    enable_docs = os.environ.get("ENABLE_DOCS", "false").strip().lower() == "true"
    raw_days = os.environ.get("INACTIVE_USER_DAYS", "").strip()
    try:
        inactive_user_days = int(raw_days) if raw_days else None
    except ValueError:
        raise RuntimeError("INACTIVE_USER_DAYS must be a whole number of at least 1") from None
    return Settings(
        database_url=url,
        pool_size=pool_size,
        service_tokens=service_tokens,
        service_token_public_keys=public_keys,
        enable_docs=enable_docs,
        inactive_user_days=inactive_user_days,
    )
