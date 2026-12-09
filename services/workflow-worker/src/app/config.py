"""Settings from the environment: database URL, service token, pool size, payload limit, consumer.

The service refuses to start without a database or without a token: it has no sign-in of its own
and is internal-only, so the shared secret is the only thing between it and the network.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

MIN_TOKEN_LENGTH = 24
DEFAULT_MAX_PAYLOAD_BYTES = 1_000_000
DEFAULT_FALLBACK_SCAN_SECONDS = 30.0


@dataclass(frozen=True)
class Settings:
    database_url: str
    pool_size: int = 5
    # Shared secret the caller sends in X-Service-Token. get_settings() always sets it.
    service_token: str | None = None
    # Only code that builds Settings by hand (tests) sets this. With no token and this False, every
    # protected route answers 401: an unset key refuses the call (ADR-0007), it never lets it in.
    allow_unauthenticated: bool = False
    max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES
    # The controller side. Off by default: the evaluation it would run is not written yet, and a
    # consumer without it would count every event as a failure.
    consumer_enabled: bool = False
    # How often the inbox is scanned when no signal comes. The signal is only a hint and can be
    # lost (a restart, a dropped connection), so this is what guarantees an event is found.
    fallback_scan_seconds: float = DEFAULT_FALLBACK_SCAN_SECONDS
    # The Workflow Runner (/wf-runner) and its read APIs. For local development and testing only: it
    # shows onboardings and lets a person fire events. Off by default; never switch it on where real
    # customers are.
    test_ui_enabled: bool = False
    # The action executor: sends the outbox rows the controller queued. Off by default, like the
    # consumer. Its timer finds failed rows whose backoff has passed, so it is shorter than a day.
    executor_enabled: bool = False
    executor_fallback_scan_seconds: float = DEFAULT_FALLBACK_SCAN_SECONDS
    # A row an executor claimed and never finished (it died) is claimed again after this long.
    executor_claim_timeout_seconds: int = 300
    # Which adapters the executor can call. ``off``: none, so every call_adapter row waits.
    # ``simulated``: the lookups, answered by a simulation (development only: no real system is
    # called). Real adapters are new modes, as they are written.
    adapters_mode: str = "off"
    # Which rules the controller can answer. ``off``: none (every fact that names a rule is false).
    # ``mock``: the required_documents rule, from a table (development only; TODO(rules-engine)).
    rules_mode: str = "off"

    @property
    def listen_dsn(self) -> str:
        """The URL in the form asyncpg takes for the connection that listens for signals."""
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


def _whole_number(name: str, default: str) -> int:
    raw = os.environ.get(name, default).strip()
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a whole number") from None
    if value < 1:
        raise RuntimeError(f"{name} must be at least 1")
    return value


def _choice(name: str, default: str, allowed: tuple[str, ...]) -> str:
    value = os.environ.get(name, default).strip().lower()
    if value not in allowed:
        raise RuntimeError(f"{name} must be one of: {', '.join(allowed)}")
    return value


def _seconds(name: str, default: float) -> float:
    raw = os.environ.get(name, str(default)).strip()
    try:
        value = float(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a number of seconds") from None
    if value <= 0:
        raise RuntimeError(f"{name} must be more than 0")
    return value


def get_settings() -> Settings:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is required")
    token = os.environ.get("WORKFLOW_WORKER_TOKEN", "").strip()
    if len(token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(
            f"WORKFLOW_WORKER_TOKEN is required (at least {MIN_TOKEN_LENGTH} characters): "
            "the service has no sign-in of its own and refuses to start unprotected"
        )
    settings = Settings(
        database_url=url,
        pool_size=_whole_number("DB_POOL_SIZE", "5"),
        service_token=token,
        max_payload_bytes=_whole_number("MAX_PAYLOAD_BYTES", str(DEFAULT_MAX_PAYLOAD_BYTES)),
        consumer_enabled=os.environ.get("WORKER_CONSUMER_ENABLED", "false").strip().lower()
        == "true",
        fallback_scan_seconds=_seconds("SCAN_FALLBACK_SECONDS", DEFAULT_FALLBACK_SCAN_SECONDS),
        test_ui_enabled=os.environ.get("WORKER_TEST_UI", "false").strip().lower() == "true",
        executor_enabled=os.environ.get("WORKER_EXECUTOR_ENABLED", "false").strip().lower()
        == "true",
        executor_fallback_scan_seconds=_seconds(
            "EXECUTOR_FALLBACK_SECONDS", DEFAULT_FALLBACK_SCAN_SECONDS
        ),
        executor_claim_timeout_seconds=_whole_number("EXECUTOR_CLAIM_TIMEOUT_SECONDS", "300"),
        adapters_mode=_choice("WORKER_ADAPTERS", "off", ("off", "simulated", "manual")),
        rules_mode=_choice("WORKER_RULES", "off", ("off", "mock", "live")),
    )
    _refuse_dev_modes_outside_local(settings)
    return settings


def _refuse_dev_modes_outside_local(settings: Settings) -> None:
    """The test UI, the simulated adapters, the mock rules and the known dev token are for a
    developer's machine. Anywhere else (an unset ENVIRONMENT counts as production, ADR-0007) they
    would serve unprotected tools or report success for calls that were never made."""
    if os.environ.get("ENVIRONMENT", "").strip().lower() == "local":
        return
    dev_modes = [
        name
        for name, on in (
            ("WORKER_TEST_UI=true", settings.test_ui_enabled),
            ("WORKER_ADAPTERS=simulated", settings.adapters_mode == "simulated"),
            ("WORKER_RULES=mock", settings.rules_mode == "mock"),
            ("the dev token", settings.service_token == "dev-token-0123456789-abcdefgh"),
        )
        if on
    ]
    if dev_modes:
        raise RuntimeError(
            f"{', '.join(dev_modes)} only with ENVIRONMENT=local (unset counts as production)"
        )
