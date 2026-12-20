"""Settings from the environment: database URL, service keys, pool size, payload limit, consumer.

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
# Where the Workflow Test Console (the test page) may be switched on: where no real customer is.
RUNNER_ENVIRONMENTS = ("local", "dev", "qa")
DEFAULT_MAX_PAYLOAD_BYTES = 1_000_000
DEFAULT_FALLBACK_SCAN_SECONDS = 30.0


@dataclass(frozen=True)
class Settings:
    database_url: str
    pool_size: int = 5
    # One key per calling service (``app.callers``); the caller sends its own in X-Service-Token and
    # the key says who is calling. get_settings() always sets them. Left empty (Settings built by
    # hand) every call to a non-public route is refused: never an allow.
    service_tokens: Mapping[str, str] = field(default_factory=dict)
    max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES
    # The controller side. Off by default: the evaluation it would run is not written yet, and a
    # consumer without it would count every event as a failure.
    consumer_enabled: bool = False
    # How often the inbox is scanned when no signal comes. The signal is only a hint and can be
    # lost (a restart, a dropped connection), so this is what guarantees an event is found.
    fallback_scan_seconds: float = DEFAULT_FALLBACK_SCAN_SECONDS
    # The Workflow Test Console's read APIs (/cases, /inbox, ...). For local development and
    # testing only: it shows onboardings and lets a person fire events. Off by default; never
    # switch it on where real customers are.
    console_api_enabled: bool = False
    # FastAPI's own /docs, /redoc and /openapi.json are open to anyone: off unless asked for.
    enable_docs: bool = False
    # The action executor: sends the outbox rows the controller queued. Off by default, like the
    # consumer. Its timer finds failed rows whose backoff has passed, so it is shorter than a day.
    executor_enabled: bool = False
    executor_fallback_scan_seconds: float = DEFAULT_FALLBACK_SCAN_SECONDS
    # A row an executor claimed and never finished (it died) is claimed again after this long.
    executor_claim_timeout_seconds: int = 300
    # A send that runs longer is a failed attempt. The claim must be at least twice this, or a slow
    # send is claimed again while it still runs and goes out twice.
    executor_send_timeout_seconds: int = 60
    # The scheduled-event carrier: delivers the reminders and expiries that come due, and warns of
    # those that are overdue or failed. Off by default; on in every deployed environment.
    scheduler_enabled: bool = False
    scheduler_interval_seconds: float = 30.0
    scheduler_overdue_grace_seconds: float = 300.0
    scheduler_alert_seconds: float = 900.0
    # Which adapters the executor can call. ``off``: none, so every call_adapter row waits.
    # ``simulated``: the lookups, answered by a simulation (development only: no real system is
    # called). Real adapters are new modes, as they are written.
    adapters_mode: str = "off"
    # Which rules the controller can answer. ``off``: none (every fact that names a rule is false).
    # ``mock``: the required_documents rule, from a table (development only; TODO(rules-engine)).
    rules_mode: str = "off"
    # The user-service, which owns tenants, users, roles and permissions (``onboard.*``): the runner
    # reads and writes them through its HTTP API, never in the database (it has no access to the
    # ``onboard`` schema). Empty when Settings is built by hand
    # (a test that brings its own ``IdentityDirectory``); get_settings() always sets both.
    user_service_url: str = ""
    user_service_token: str = field(default="", repr=False)
    user_service_timeout_seconds: float = 5.0
    # The configurator-service, which owns the ``config`` schema (the workflow definition and the
    # catalogues): the runner reads it through the service's read API, never in the database (it
    # has no access to the ``config`` schema). Empty when Settings is built by hand (a test that
    # brings its own ``ConfigCatalog``); get_settings() always sets both.
    configurator_service_url: str = ""
    configurator_service_token: str = field(default="", repr=False)
    configurator_service_timeout_seconds: float = 5.0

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


def _service_tokens(raw: str) -> dict[str, str]:
    """``{"bff-internal": "<key>", "event-source": "<key>"}``: a key per calling service. Each
    caller sends its own key (the staff BFF as its ``WORKFLOW_RUNNER_TOKEN``)."""
    problem = (
        "WORKFLOW_RUNNER_TOKENS is required: a JSON object of calling service -> its own key "
        '(for example {"bff-internal": "<key>", "event-source": "<key>"}). The single shared '
        "WORKFLOW_RUNNER_TOKEN is no longer read by this service, and neither are "
        "WORKFLOW_WORKER_TOKEN and WORKFLOW_WORKER_TOKENS (its former name)"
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
                f"WORKFLOW_RUNNER_TOKENS names an unknown caller {name!r} "
                f"(known: {', '.join(sorted(KNOWN_CALLERS))})"
            )
        if len(key) < MIN_TOKEN_LENGTH:
            raise RuntimeError(
                f"WORKFLOW_RUNNER_TOKENS: the key of {name!r} must be at least "
                f"{MIN_TOKEN_LENGTH} characters"
            )
    if len(set(tokens.values())) != len(tokens):
        raise RuntimeError("WORKFLOW_RUNNER_TOKENS: two callers have the same key")
    return tokens


def get_settings() -> Settings:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is required")
    tokens = _service_tokens(os.environ.get("WORKFLOW_RUNNER_TOKENS", ""))
    send_timeout = _whole_number("EXECUTOR_SEND_TIMEOUT_SECONDS", "60")
    if _whole_number("EXECUTOR_CLAIM_TIMEOUT_SECONDS", "300") < 2 * send_timeout:
        raise RuntimeError(
            "EXECUTOR_CLAIM_TIMEOUT_SECONDS must be at least twice EXECUTOR_SEND_TIMEOUT_SECONDS"
        )
    user_service_url = os.environ.get("USER_SERVICE_URL", "").strip().rstrip("/")
    user_service_token = os.environ.get("USER_SERVICE_TOKEN", "").strip()
    if not user_service_url:
        raise RuntimeError(
            "USER_SERVICE_URL is required: the customer tenant and its contact are made through "
            "the user-service"
        )
    if len(user_service_token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(
            f"USER_SERVICE_TOKEN is required (at least {MIN_TOKEN_LENGTH} characters): the "
            "runner's own key in the user-service's USER_SERVICE_TOKENS (caller 'workflow-runner')"
        )
    configurator_url = os.environ.get("CONFIGURATOR_SERVICE_URL", "").strip().rstrip("/")
    configurator_token = os.environ.get("CONFIGURATOR_SERVICE_TOKEN", "").strip()
    if not configurator_url:
        raise RuntimeError(
            "CONFIGURATOR_SERVICE_URL is required: the workflow definition and the catalogues "
            "are read from the configurator-service"
        )
    if len(configurator_token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(
            f"CONFIGURATOR_SERVICE_TOKEN is required (at least {MIN_TOKEN_LENGTH} characters): "
            "the runner's own key in the configurator-service's CONFIGURATOR_SERVICE_TOKENS "
            "(caller 'workflow-runner')"
        )
    if os.environ.get("WORKER_TEST_UI", "").strip().lower() == "true":
        raise RuntimeError(
            "WORKER_TEST_UI is no longer read: the page is gone and the switch was renamed to "
            "WORKER_CONSOLE_API (the Workflow Test Console is in web-internal)"
        )
    console_api = os.environ.get("WORKER_CONSOLE_API", "false").strip().lower() == "true"
    # The Runner lets a person fire events and answer tasks: only where no real customer is. An
    # unset ENVIRONMENT counts as production (ADR-0007), like the other services. "dev" is the
    # shared development and QA environments (test data only); stage, uat and prod are never listed.
    environment = os.environ.get("ENVIRONMENT", "").strip().lower()
    if console_api and environment not in RUNNER_ENVIRONMENTS:
        raise RuntimeError(
            "WORKER_CONSOLE_API=true is allowed only with ENVIRONMENT="
            f"{' or '.join(RUNNER_ENVIRONMENTS)}: "
            "the Workflow Test Console must never run where real customers are"
        )
    return Settings(
        database_url=url,
        pool_size=_whole_number("DB_POOL_SIZE", "5"),
        service_tokens=tokens,
        max_payload_bytes=_whole_number("MAX_PAYLOAD_BYTES", str(DEFAULT_MAX_PAYLOAD_BYTES)),
        consumer_enabled=os.environ.get("WORKER_CONSUMER_ENABLED", "false").strip().lower()
        == "true",
        fallback_scan_seconds=_seconds("SCAN_FALLBACK_SECONDS", DEFAULT_FALLBACK_SCAN_SECONDS),
        enable_docs=os.environ.get("WORKER_ENABLE_DOCS", "false").strip().lower() == "true",
        console_api_enabled=console_api,
        executor_enabled=os.environ.get("WORKER_EXECUTOR_ENABLED", "false").strip().lower()
        == "true",
        executor_fallback_scan_seconds=_seconds(
            "EXECUTOR_FALLBACK_SECONDS", DEFAULT_FALLBACK_SCAN_SECONDS
        ),
        executor_claim_timeout_seconds=_whole_number("EXECUTOR_CLAIM_TIMEOUT_SECONDS", "300"),
        executor_send_timeout_seconds=send_timeout,
        # On unless local: a deployed worker that forgot it would never fire a reminder or expiry
        scheduler_enabled=os.environ.get(
            "WORKER_SCHEDULER_ENABLED",
            "false" if os.environ.get("ENVIRONMENT", "").strip().lower() == "local" else "true",
        )
        .strip()
        .lower()
        == "true",
        scheduler_interval_seconds=_seconds("SCHEDULER_INTERVAL_SECONDS", 30.0),
        scheduler_overdue_grace_seconds=_seconds("SCHEDULER_OVERDUE_GRACE_SECONDS", 300.0),
        scheduler_alert_seconds=_seconds("SCHEDULER_ALERT_SECONDS", 900.0),
        adapters_mode=_choice("WORKER_ADAPTERS", "off", ("off", "simulated", "manual")),
        rules_mode=_choice("WORKER_RULES", "off", ("off", "mock")),
        user_service_url=user_service_url,
        user_service_token=user_service_token,
        user_service_timeout_seconds=_seconds("USER_SERVICE_TIMEOUT_SECONDS", 5.0),
        configurator_service_url=configurator_url,
        configurator_service_token=configurator_token,
        configurator_service_timeout_seconds=_seconds("CONFIGURATOR_SERVICE_TIMEOUT_SECONDS", 5.0),
    )
