"""Settings from the environment: database URL, service keys, pool size, payload limit, consumer.

The service refuses to start without a database or without a key per calling service: it has no
sign-in of its own and is internal-only, so the keys are the only thing between it and the network.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from integration_core import AuditConfig, RetryPolicy, Timeouts, worst_case_seconds

from app.callers import KNOWN_CALLERS

MIN_TOKEN_LENGTH = 24
# Where the Workflow Runner (the test page) may be switched on: where no real customer is.
RUNNER_ENVIRONMENTS = ("local", "dev", "qa")
DEFAULT_MAX_PAYLOAD_BYTES = 1_000_000
DEFAULT_FALLBACK_SCAN_SECONDS = 30.0


NPI_DEFAULT_TIMEOUTS = Timeouts(connect=3.0, request=10.0, response=5.0, total=8.0)
# The catalog timeout of npi.lookup (config.adapter_operation.default_timeout, a released seed). The
# whole call, every attempt and wait, has to fit in it or the retries can never run.
NPI_CATALOG_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class NpiSettings:
    """The NPI registry (NPPES): a public API, so no credentials. Mode ``live`` calls it for real,
    whatever ``WORKER_ADAPTERS`` says; empty follows ``WORKER_ADAPTERS`` (the simulated lookup).
    The URL and the API version are configuration because the registry can change either
    (ADR-0010).
    """

    mode: str = ""
    base_url: str = "https://npiregistry.cms.hhs.gov/api/"
    api_version: str = "2.1"
    # connect / request / response / whole attempt, from NPI_TIMEOUT_*, then INTEGRATION_TIMEOUT_*.
    # The total is per attempt. All attempts (1 + max_retries) plus the retry waits (up to 5 s)
    # must fit in the catalog timeout of npi.lookup (30 s): 3 * 8 + 5 = 29.
    timeouts: Timeouts = NPI_DEFAULT_TIMEOUTS
    # the standard limit per runner process; with several replicas the registry sees the sum
    rate_per_second: float = 5.0
    rate_burst: int = 10
    max_retries: int = 2

    @property
    def live(self) -> bool:
        return self.mode == "live"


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
    # The Workflow Runner (/wf-runner) and its read APIs. For local development and testing only: it
    # shows onboardings and lets a person fire events. Off by default; never switch it on where real
    # customers are.
    test_ui_enabled: bool = False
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
    npi: NpiSettings = field(default_factory=NpiSettings)
    # What is archived of each call to an outside system (INTEGRATION_AUDIT_*). Off by default.
    audit: AuditConfig = field(default_factory=AuditConfig)

    @property
    def listen_dsn(self) -> str:
        """The URL in the form asyncpg takes for the connection that listens for signals."""
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


def _whole_number(name: str, default: str, minimum: int = 1) -> int:
    raw = os.environ.get(name, default).strip()
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a whole number") from None
    if value < minimum:
        raise RuntimeError(f"{name} must be at least {minimum}")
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


def _timeouts(vendor: str, defaults: Timeouts) -> Timeouts:
    env = dict(os.environ)
    # NPI_TIMEOUT_READ_SECONDS was the name before the framework split request and response
    legacy = env.get(f"{vendor}_TIMEOUT_READ_SECONDS")
    if legacy is not None:
        env.setdefault(f"{vendor}_TIMEOUT_RESPONSE_SECONDS", legacy)
    try:
        return Timeouts.from_env(vendor, env, defaults)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from None


def _audit_config() -> AuditConfig:
    try:
        return AuditConfig.from_env()
    except ValueError as exc:
        raise RuntimeError(str(exc)) from None


def _check_npi_budget(npi: NpiSettings, send_timeout: int) -> None:
    """Refuse to start when one NPI call can outlast the time it is given: the catalog timeout and
    the executor's send timeout. A framework-wide INTEGRATION_TIMEOUT_TOTAL_SECONDS can raise the
    per-attempt ceiling past the budget without anyone noticing; this is where it is caught."""
    worst = worst_case_seconds(npi.timeouts.total, RetryPolicy(max_retries=npi.max_retries))
    if os.environ.get("NPI_OAUTH_TOKEN_URL", "").strip():
        worst += npi.timeouts.total  # a token request in front of the call
    budget = min(NPI_CATALOG_TIMEOUT_SECONDS, float(send_timeout))
    if npi.live and worst > budget:
        raise RuntimeError(
            f"the NPI call can take {worst:g} s in the worst case (attempts x "
            f"NPI_TIMEOUT_TOTAL_SECONDS + retry waits) but only {budget:g} s are allowed (the "
            "npi.lookup catalog timeout and EXECUTOR_SEND_TIMEOUT_SECONDS): lower "
            "NPI_TIMEOUT_TOTAL_SECONDS or NPI_MAX_RETRIES"
        )


def _npi_settings() -> NpiSettings:
    defaults = NpiSettings()
    url = os.environ.get("NPI_BASE_URL", defaults.base_url).strip()
    local = os.environ.get("ENVIRONMENT", "").strip().lower() == "local"
    if not (url.startswith("https://") or (local and url.startswith("http://"))):
        raise RuntimeError("NPI_BASE_URL must be an https:// URL")
    return NpiSettings(
        mode=_choice("NPI_MODE", "", ("", "live")),
        base_url=url,
        api_version=os.environ.get("NPI_API_VERSION", defaults.api_version).strip(),
        timeouts=_timeouts("NPI", NPI_DEFAULT_TIMEOUTS),
        rate_per_second=_seconds("NPI_RATE_LIMIT_PER_SECOND", 5.0),
        rate_burst=_whole_number("NPI_RATE_LIMIT_BURST", "10"),
        max_retries=_whole_number("NPI_MAX_RETRIES", "2", minimum=0),
    )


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
    test_ui = os.environ.get("WORKER_TEST_UI", "false").strip().lower() == "true"
    # The Runner lets a person fire events and answer tasks: only where no real customer is. An
    # unset ENVIRONMENT counts as production (ADR-0007), like the other services. "dev" is the
    # shared development and QA environments (test data only); stage, uat and prod are never listed.
    if test_ui and os.environ.get("ENVIRONMENT", "").strip().lower() not in RUNNER_ENVIRONMENTS:
        raise RuntimeError(
            "WORKER_TEST_UI=true is allowed only with ENVIRONMENT="
            f"{' or '.join(RUNNER_ENVIRONMENTS)}: "
            "the Workflow Runner must never run where real customers are"
        )
    npi = _npi_settings()
    _check_npi_budget(npi, send_timeout)
    return Settings(
        database_url=url,
        pool_size=_whole_number("DB_POOL_SIZE", "5"),
        service_tokens=tokens,
        max_payload_bytes=_whole_number("MAX_PAYLOAD_BYTES", str(DEFAULT_MAX_PAYLOAD_BYTES)),
        consumer_enabled=os.environ.get("WORKER_CONSUMER_ENABLED", "false").strip().lower()
        == "true",
        fallback_scan_seconds=_seconds("SCAN_FALLBACK_SECONDS", DEFAULT_FALLBACK_SCAN_SECONDS),
        enable_docs=os.environ.get("WORKER_ENABLE_DOCS", "false").strip().lower() == "true",
        test_ui_enabled=test_ui,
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
        npi=npi,
        audit=_audit_config(),
    )
