"""Settings read from the environment. The service refuses to start without a database."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass

MIN_TOKEN_LENGTH = 24


@dataclass(frozen=True)
class Settings:
    database_url: str
    # Shared secret the BFF sends in X-Service-Token. Required (at least MIN_TOKEN_LENGTH
    # characters): Settings cannot be built without one, so the service never runs unprotected.
    service_token: str
    pool_size: int = 5
    # TEMPORARY (guard demo, removed with it): mount the two guarded /demo routes, and the public
    # keys (key id -> PEM) that verify the service tokens the BFF signs.
    enable_guard_demo: bool = False
    service_token_public_keys: Mapping[str, str] | None = None
    # Serve /docs, /redoc and /openapi.json. They sit outside the guard, so off unless asked for.
    enable_docs: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.service_token, str) or len(self.service_token) < MIN_TOKEN_LENGTH:
            raise RuntimeError(
                f"USER_SERVICE_TOKEN is required (at least {MIN_TOKEN_LENGTH} characters): "
                "the service has no sign-in of its own and refuses to start unprotected"
            )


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

    demo = os.environ.get("ENABLE_GUARD_DEMO", "false").strip().lower() == "true"
    public_keys: dict[str, str] | None = None
    if demo:
        raw_keys = os.environ.get("SERVICE_TOKEN_PUBLIC_KEYS", "").strip()
        try:
            parsed = json.loads(raw_keys) if raw_keys else {}
        except ValueError:
            parsed = None
        if not isinstance(parsed, dict) or not parsed:
            raise RuntimeError(
                "ENABLE_GUARD_DEMO=true needs SERVICE_TOKEN_PUBLIC_KEYS: a JSON object of "
                "key id -> PEM public key"
            )
        public_keys = {str(k): str(v).replace("\\n", "\n") for k, v in parsed.items()}
    enable_docs = os.environ.get("ENABLE_DOCS", "false").strip().lower() == "true"
    return Settings(
        database_url=url,
        pool_size=pool_size,
        service_token=token,
        enable_guard_demo=demo,
        service_token_public_keys=public_keys,
        enable_docs=enable_docs,
    )
