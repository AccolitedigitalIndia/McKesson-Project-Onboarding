"""Settings read from the environment. The service refuses to start without a database."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass

from app.callers import KNOWN_CALLERS

MIN_TOKEN_LENGTH = 24
# The runner's EXECUTOR_SEND_TIMEOUT_SECONDS (150) less the 15 s margin of its settings overlay
# (BUDGET_MARGIN_SECONDS in the runner's onboarding_settings_overlay.py).
DEFAULT_MAX_LOOKUP_BUDGET_SECONDS = 135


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
    # The longest a lookup source (every try to its timeout, plus the waits between) may take
    # when it is saved. It is the runner's send budget (EXECUTOR_SEND_TIMEOUT_SECONDS, default 150)
    # less a margin of 5 seconds, so a setting can never make a lookup outlast the send.
    max_lookup_budget_seconds: int = DEFAULT_MAX_LOOKUP_BUDGET_SECONDS

    def __post_init__(self) -> None:
        tokens = self.service_tokens
        if not isinstance(tokens, Mapping) or not tokens:
            raise RuntimeError(
                "CASE_SERVICE_TOKENS needs at least one caller's key: the service has no "
                "sign-in of its own and refuses to start unprotected"
            )
        for name, key in tokens.items():
            if name not in KNOWN_CALLERS:
                # A typo would silently lock that service out: stop at start-up instead.
                raise RuntimeError(
                    f"CASE_SERVICE_TOKENS names an unknown caller {name!r} "
                    f"(known: {', '.join(sorted(KNOWN_CALLERS))})"
                )
            if not isinstance(key, str) or len(key) < MIN_TOKEN_LENGTH:
                raise RuntimeError(
                    f"CASE_SERVICE_TOKENS: the key of {name!r} must be at least "
                    f"{MIN_TOKEN_LENGTH} characters"
                )
        if len(set(tokens.values())) != len(tokens):
            # The key is the only thing that says who is calling.
            raise RuntimeError("CASE_SERVICE_TOKENS: two callers have the same key")


def _service_tokens(raw: str) -> dict[str, str]:
    """``{"workflow-runner": "<key>", "bff-internal": "<key>"}``: a key per calling service. The
    caller sends its key in ``X-Service-Token`` (each reads its own from ``CASE_SERVICE_TOKEN``)."""
    problem = (
        "CASE_SERVICE_TOKENS is required: a JSON object of calling service -> its own key "
        '(for example {"workflow-runner": "<key>"})'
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
    service_tokens = _service_tokens(os.environ.get("CASE_SERVICE_TOKENS", ""))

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
    raw_budget = os.environ.get(
        "ONBOARDING_MAX_LOOKUP_BUDGET_SECONDS", str(DEFAULT_MAX_LOOKUP_BUDGET_SECONDS)
    )
    try:
        budget = int(raw_budget)
    except ValueError:
        budget = 0
    if budget < 1:
        raise RuntimeError(
            "ONBOARDING_MAX_LOOKUP_BUDGET_SECONDS must be a whole number of seconds (1+)"
        )
    return Settings(
        database_url=url,
        pool_size=pool_size,
        service_tokens=service_tokens,
        service_token_public_keys=public_keys,
        enable_docs=enable_docs,
        max_lookup_budget_seconds=budget,
    )
