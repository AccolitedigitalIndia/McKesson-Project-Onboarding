"""Settings from the environment: database URL, service keys, user-service key.

The service refuses to start without a database or without a key per calling service: it has no
sign-in of its own and is internal-only, so the keys are the only thing between it and the network.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.callers import KNOWN_CALLERS

MIN_TOKEN_LENGTH = 24
# Where an edit with no person behind it (the local Runner, no sign-in) is allowed: only on a
# developer's machine. ``dev`` is a deployed environment (the BFF always sends the signed-in person
# there), and QA is where the two-person rule (author != approver) is exercised for real.
DEV_ENVIRONMENTS = ("local",)


@dataclass(frozen=True)
class Settings:
    database_url: str
    pool_size: int = 5
    # One key per calling service (``app.callers``); the caller sends its own in X-Service-Token and
    # the key says who is calling. get_settings() always sets them. Left empty (Settings built by
    # hand) every call to a non-public route is refused: never an allow.
    service_tokens: Mapping[str, str] = field(default_factory=dict)
    # The user-service owns roles and permissions (``onboard.*``): this service reads none of it
    # in the database, it asks the user-service on every call made for a person.
    user_service_url: str = ""
    user_service_token: str = field(default="", repr=False)
    user_service_timeout_seconds: float = 5.0
    # A call with no X-Actor-Uid is made by the system user (the local Runner has no sign-in); it
    # may edit but never approve or publish. get_settings() allows it only with ENVIRONMENT=local.
    allow_dev_actor: bool = False
    # Serve /docs, /redoc and /openapi.json. They sit outside the guard, so off unless asked for.
    enable_docs: bool = False


def _whole_number(name: str, default: str) -> int:
    raw = os.environ.get(name, default).strip()
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a whole number") from None
    if value < 1:
        raise RuntimeError(f"{name} must be at least 1")
    return value


def _seconds(name: str, default: str) -> float:
    raw = os.environ.get(name, default).strip()
    try:
        value = float(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a number of seconds") from None
    if not 0 < value < float("inf"):
        raise RuntimeError(f"{name} must be greater than 0")
    return value


def _service_tokens(raw: str) -> dict[str, str]:
    """``{"bff-internal": "<key>", "workflow-runner": "<key>"}``: a key per calling service."""
    problem = (
        "CONFIGURATOR_SERVICE_TOKENS is required: a JSON object of calling service -> its own key "
        '(for example {"bff-internal": "<key>", "workflow-runner": "<key>"})'
    )
    try:
        parsed = json.loads(raw) if raw.strip() else None
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict) or not parsed:
        raise RuntimeError(problem)
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in parsed.items()):
        raise RuntimeError(problem)
    tokens = {k: v.strip() for k, v in parsed.items()}
    for name, key in tokens.items():
        if name not in KNOWN_CALLERS:
            raise RuntimeError(
                f"CONFIGURATOR_SERVICE_TOKENS names an unknown caller {name!r} "
                f"(known: {', '.join(sorted(KNOWN_CALLERS))})"
            )
        if len(key) < MIN_TOKEN_LENGTH:
            raise RuntimeError(
                f"CONFIGURATOR_SERVICE_TOKENS: the key of {name!r} must be at least "
                f"{MIN_TOKEN_LENGTH} characters"
            )
    if len(set(tokens.values())) != len(tokens):
        raise RuntimeError("CONFIGURATOR_SERVICE_TOKENS: two callers have the same key")
    return tokens


def get_settings() -> Settings:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is required")
    tokens = _service_tokens(os.environ.get("CONFIGURATOR_SERVICE_TOKENS", ""))
    user_service_url = os.environ.get("USER_SERVICE_URL", "").strip().rstrip("/")
    user_service_token = os.environ.get("USER_SERVICE_TOKEN", "").strip()
    if not user_service_url:
        raise RuntimeError(
            "USER_SERVICE_URL is required: who may configure is asked of the user-service"
        )
    if len(user_service_token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(
            f"USER_SERVICE_TOKEN is required (at least {MIN_TOKEN_LENGTH} characters): this "
            "service's own key in the user-service's USER_SERVICE_TOKENS "
            "(caller 'configurator-service')"
        )
    # An edit by the system user, with no person: only where no real customer is. An unset
    # ENVIRONMENT counts as production (ADR-0007), like the other services.
    environment = os.environ.get("ENVIRONMENT", "").strip().lower()
    dev_actor = os.environ.get("CONFIGURATOR_ALLOW_DEV_ACTOR", "false").strip().lower() == "true"
    if dev_actor and environment not in DEV_ENVIRONMENTS:
        raise RuntimeError(
            "CONFIGURATOR_ALLOW_DEV_ACTOR=true is allowed only with ENVIRONMENT="
            f"{' or '.join(DEV_ENVIRONMENTS)}: an edit with no person behind it must never be "
            "possible where real customers are"
        )
    return Settings(
        database_url=url,
        pool_size=_whole_number("DB_POOL_SIZE", "5"),
        service_tokens=tokens,
        user_service_url=user_service_url,
        user_service_token=user_service_token,
        user_service_timeout_seconds=_seconds("USER_SERVICE_TIMEOUT_SECONDS", "5"),
        allow_dev_actor=dev_actor,
        enable_docs=os.environ.get("CONFIGURATOR_ENABLE_DOCS", "false").strip().lower() == "true",
    )
