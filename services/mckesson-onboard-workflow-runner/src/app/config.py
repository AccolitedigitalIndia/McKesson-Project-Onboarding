"""Settings from the environment: database URL, service keys, pool size, payload limit, consumer.

The service refuses to start without a database or without a key per calling service: it has no
sign-in of its own and is internal-only, so the keys are the only thing between it and the network.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from integration_core import AuditConfig, OAuthConfig, RetryPolicy, Timeouts, worst_case_seconds
from mckesson_logging import get_logger

from app.callers import KNOWN_CALLERS
from app.event_source_oidc import EventSourceOidc
from app.ingest.settings import runner_url
from app.temporal.models import MAX_SEND_TIMEOUT_SECONDS

log = get_logger(__name__)

MIN_TOKEN_LENGTH = 24
# Where the Workflow Test Console (the test page) may be switched on: where no real customer is.
RUNNER_ENVIRONMENTS = ("local", "dev", "qa")
DEFAULT_MAX_PAYLOAD_BYTES = 1_000_000
DEFAULT_FALLBACK_SCAN_SECONDS = 30.0
DEFAULT_SERVICE_TIMEOUT_SECONDS = 5.0
# Flow v2.1, step 1: a lookup that does not answer in 60 s is asked once more, then it is
# marked not enriched.
DEFAULT_LOOKUP_TIMEOUT_SECONDS = 60.0
DEFAULT_INTAKE_WAIT_SECONDS = 5.0
DEFAULT_ORPHAN_CASE_AGE_SECONDS = 3600.0


NPI_DEFAULT_TIMEOUTS = Timeouts(connect=3.0, request=10.0, response=5.0, total=8.0)
# The catalog timeout of npi.lookup (config.adapter_operation.default_timeout, a released seed). The
# whole call, every attempt and wait, has to fit in it or the retries can never run.
NPI_CATALOG_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class NpiSettings:
    """The NPI registry (NPPES): a public API, so no credentials. Mode ``live`` calls it for real,
    whatever ``WORKER_ADAPTERS`` says; empty follows ``WORKER_ADAPTERS`` (the simulated lookup).
    The URL and the API version are configuration because the registry can change either
    (ADR-0011).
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
    # Whether the archive keeps request and response bodies of this lookup. Off: the registry's
    # answers hold names, addresses, phone numbers and licence numbers of providers (public data,
    # not PHI), and the archive keeps them for years. Turn on only after the classification and
    # retention decision is recorded.
    archive_bodies: bool = False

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
    # The ingest process (``event-source``) may send an OAuth 2.0 access token instead of its key
    # (``app.event_source_oidc``). None: only the keys are accepted.
    event_source_oidc: EventSourceOidc | None = None
    max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES
    # How often the bridge looks for cases with a new event when no signal comes. The signal is only
    # a hint and can be lost (a restart, a dropped connection), so this is what guarantees an event
    # is found.
    fallback_scan_seconds: float = DEFAULT_FALLBACK_SCAN_SECONDS
    # The Workflow Test Console's read APIs (/cases, /inbox, ...). For local development and
    # testing only: it shows onboardings and lets a person fire events. Off by default; never
    # switch it on where real customers are.
    console_api_enabled: bool = False
    # FastAPI's own /docs, /redoc and /openapi.json are open to anyone: off unless asked for.
    enable_docs: bool = False
    # A send that runs longer is a failed attempt. The row's claim lasts twice this, or a slow send
    # is claimed again while it still runs and goes out twice. A lookup is tried twice inside one
    # send, so this is more than twice ``lookup_timeout_seconds``.
    executor_send_timeout_seconds: int = 150
    # How long one try of a lookup (LexisNexis, HIBCC, NPI) may take. It is tried a second time.
    lookup_timeout_seconds: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS
    # A case with no start event in the inbox after this long is reported (PR 89 review, item 5):
    # its intake failed after case-service committed it, and no re-send may be coming.
    orphan_case_age_seconds: float = DEFAULT_ORPHAN_CASE_AGE_SECONDS
    # What holds a scheduled event until it is due. ``none``: nothing (the saved row is delivered by
    # the polling scheduler). ``servicebus``: a scheduled Azure Service Bus message, delivered by
    # the timer-listener service. A deployed worker signs in with its managed identity
    # (``servicebus_namespace``); a connection string is accepted only with ENVIRONMENT=local.
    timer_carrier: str = "none"
    servicebus_namespace: str | None = None
    servicebus_queue: str | None = None
    servicebus_connection_string: str | None = field(default=None, repr=False)
    # Once, at start: publish every row still ``scheduled`` (the cut-over to Service Bus: rows saved
    # while ``timer_carrier`` was ``none`` were never published). Off after the cut-over.
    timer_republish_on_start: bool = False
    # Which adapters the executor can call. ``off``: none, so every call_adapter row waits.
    # ``simulated``: the lookups, answered by a simulation (development only: no real system is
    # called). Real adapters are new modes, as they are written.
    adapters_mode: str = "off"
    # Which rules the controller can answer. ``off``: none (every fact that names a rule is false).
    # ``mock``: the required_documents rule, from a table (development only; TODO(rules-engine)).
    # ``engine``: the real rule engine on the seed rules, the mock for the rules it lacks
    # (ENVIRONMENT=local only).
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
    # The invitation service (``invite_user``): where it is, the key it admits this service with
    # (its INTERNAL_API_KEY), and how long one call may take. Unset: the invitation is the mock
    # (or, in ``manual`` mode, a task for a person). Both are set together or neither.
    invitation_service_url: str = ""
    invitation_service_api_key: str = field(default="", repr=False)  # a secret: never in a repr
    invitation_service_timeout_seconds: float = 20.0
    # ``manual`` mode only: the invitation does not wait for a person to approve a task, the system
    # answers it itself (the same as the mock, or the invitation service when it is set). The other
    # adapters stay manual. Development and QA only (``INVITATION_AUTO_APPROVE``).
    invitation_auto_approve: bool = False
    # How often the runner passes on invitation bounces that are on record (the BFF's record on the
    # contact) but never reached their case, for example because the runner was down when the BFF
    # called. Once at start-up as well. 0 switches it off. See ``runtime/bounces.py``.
    bounce_reconcile_seconds: float = 300.0
    npi: NpiSettings = field(default_factory=NpiSettings)
    # What is archived of each call to an outside system (INTEGRATION_AUDIT_*). Off by default.
    audit: AuditConfig = field(default_factory=AuditConfig)
    # Temporal (ADR-0010, spike): the worker that runs the workflows and activities, in this
    # process. Off by default: nothing runs on Temporal yet, and a worker needs a server.
    temporal_enabled: bool = False
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "onboarding"
    # The web UI of the Temporal server, for the link on the runner page (empty: no link).
    temporal_ui_url: str = ""
    # On start, wake every open case so each has a workflow (cut-over: state is in PostgreSQL, so
    # adopting a case is starting its workflow). Harmless to leave on: a workflow that is running
    # just gets a wake-up.
    temporal_adopt_on_start: bool = True
    # The most activities (evaluations, sends, scheduled deliveries) this worker runs at once. Each
    # evaluation holds a case's state and definition in memory, and adopting on start wakes every
    # open case together: without a bound (the SDK allows 100) a backlog runs the pod out of memory.
    temporal_max_concurrent_activities: int = 10
    # How to reach a server that is not the local dev one (phase 8). ``temporal_tls``: connect over
    # TLS; with a client certificate and key it is mutual TLS (a self-hosted server), with
    # ``temporal_api_key`` it is Temporal Cloud. The key is a secret: it comes from the environment
    # (a Key Vault secret in the cluster) and is never logged.
    temporal_tls: bool = False
    temporal_tls_ca_file: str = ""
    temporal_tls_cert_file: str = ""
    temporal_tls_key_file: str = ""
    temporal_api_key: str = field(default="", repr=False)
    # Scheduled jobs (MPL-1172, packages/python/mckesson-onboard-jobs): a Temporal Schedule for each
    # job, created when the worker starts. Off by default: a job writes to the database on a clock,
    # so an environment opts in. The cron is in UTC; ``INACTIVE_USER_DAYS`` (the job's limit) is
    # read from the environment by the job, not here.
    scheduled_jobs_enabled: bool = False
    inactive_users_cron: str = "0 2 * * *"
    # Only an explicit ``SCHEDULED_JOBS_ENABLED=false`` deletes a Schedule that exists. With the
    # flag unset (QA, stage, prod, a developer's runner) no Schedule is touched at all.
    scheduled_jobs_remove_when_off: bool = False
    # How often the worker looks for department tasks that wait too long for an assignee, and for
    # assignees who left (seconds, more than 0; 0 here means off, which ``ASSIGNMENT_ALERTS=false``
    # sets). See ``app/task_types.py``.
    assignment_alert_seconds: float = 0.0

    # The services the runner asks to make the tenant, the case and the records of an onboarding.
    # Empty in a Settings built by hand (tests inject their own clients); get_settings() requires
    # all four, so a deployed runner never starts without them.
    case_service_url: str = ""
    case_service_token: str = ""
    # How long one call to either service may take. Intake makes the calls while it holds a database
    # connection (and, for a start event, the opportunity lock), so a service that never answers
    # holds them for this long, per call. Short on purpose: the sender and the Kafka ingest retry a
    # 503.
    service_timeout_seconds: float = DEFAULT_SERVICE_TIMEOUT_SECONDS
    # The onboarding settings (MPL-1081/1082) are read from case-service and kept this long (a saved
    # change reaches the next case within it). ``defaults``: no call, the built-in settings (local
    # development and tests).
    onboarding_settings_cache_seconds: float = 10.0
    onboarding_settings_source: str = "service"
    # How many events POST /events works on at once. ``None``: the pool size, which leaves the
    # overflow connections for /ready, the consumer and the executor. One more waits up to
    # ``intake_wait_seconds`` for a slot and is then turned away with a 503 ``runner_busy``.
    intake_concurrency: int | None = None
    intake_wait_seconds: float = DEFAULT_INTAKE_WAIT_SECONDS

    @property
    def intake_slots(self) -> int:
        return self.intake_concurrency or self.pool_size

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


def _text(name: str, default: str) -> str:
    value = os.environ.get(name, default).strip()
    if not value:
        raise RuntimeError(f"{name} must not be empty")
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


def _seconds_or_off(name: str, default: float) -> float:
    """Like ``_seconds``, but 0 is allowed and means off."""
    raw = os.environ.get(name, "").strip()
    if raw in ("0", "0.0"):
        return 0.0
    return _seconds(name, default)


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
    try:  # a partial or insecure NPI_OAUTH_* stops the start here, not on the first call
        OAuthConfig.from_env("NPI")
    except ValueError as exc:
        raise RuntimeError(str(exc)) from None
    return NpiSettings(
        mode=_choice("NPI_MODE", "", ("", "live")),
        base_url=url,
        api_version=os.environ.get("NPI_API_VERSION", defaults.api_version).strip(),
        timeouts=_timeouts("NPI", NPI_DEFAULT_TIMEOUTS),
        rate_per_second=_seconds("NPI_RATE_LIMIT_PER_SECOND", 5.0),
        rate_burst=_whole_number("NPI_RATE_LIMIT_BURST", "10"),
        max_retries=_whole_number("NPI_MAX_RETRIES", "2", minimum=0),
        archive_bodies=_flag("NPI_ARCHIVE_BODIES", "false"),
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


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(
            f"{name} is required: the runner asks case-service and user-service to make the "
            "tenant, the case and its records, and cannot take a start event without them"
        )
    return value


def _service(url_name: str, token_name: str) -> tuple[str, str]:
    """A service the runner calls: its address (http only inside the cluster or on this machine,
    as the ingest requires of the runner's) and its key (long enough), checked at start-up."""
    url = runner_url(_required(url_name), url_name)
    token = _required(token_name)
    if len(token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(f"{token_name} must be at least {MIN_TOKEN_LENGTH} characters")
    return url, token


def _invitation_service(send_timeout_seconds: int) -> tuple[str, str, float]:
    """INVITATION_SERVICE_URL, INVITATION_SERVICE_API_KEY and the per-call timeout, checked.

    The URL and the key come together or not at all. One call must end before the executor's own
    send timeout cancels the whole send, or the cancel would hide the real error.
    """
    url = os.environ.get("INVITATION_SERVICE_URL", "").strip()
    key = os.environ.get("INVITATION_SERVICE_API_KEY", "").strip()
    timeout = _seconds("INVITATION_SERVICE_TIMEOUT_SECONDS", 20.0)
    if bool(url) != bool(key):
        raise RuntimeError(
            "INVITATION_SERVICE_URL and INVITATION_SERVICE_API_KEY must be set together"
        )
    if url and not url.lower().startswith(("http://", "https://")):
        raise RuntimeError("INVITATION_SERVICE_URL must start with http:// or https://")
    if url and timeout >= send_timeout_seconds:
        raise RuntimeError(
            "INVITATION_SERVICE_TIMEOUT_SECONDS must be less than EXECUTOR_SEND_TIMEOUT_SECONDS"
        )
    return url, key, timeout


def _event_source_oidc() -> EventSourceOidc | None:
    try:
        return EventSourceOidc.from_env()
    except ValueError as exc:  # names the variables, never a value
        raise RuntimeError(str(exc)) from None


# The environments that may let the system answer the invitation task itself.
AUTO_APPROVE_ENVS = frozenset({"local", "dev", "development", "qa"})


def _flag(name: str, default: str = "false") -> bool:
    return os.environ.get(name, default).strip().lower() == "true"


def get_settings() -> Settings:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is required")
    tokens = _service_tokens(os.environ.get("WORKFLOW_RUNNER_TOKENS", ""))
    send_timeout = _whole_number("EXECUTOR_SEND_TIMEOUT_SECONDS", "150")
    lookup_timeout = _seconds("LOOKUP_TIMEOUT_SECONDS", DEFAULT_LOOKUP_TIMEOUT_SECONDS)
    if send_timeout <= 2 * lookup_timeout:
        raise RuntimeError(
            "EXECUTOR_SEND_TIMEOUT_SECONDS must be more than twice LOOKUP_TIMEOUT_SECONDS: "
            "a lookup is tried twice inside one send"
        )
    if send_timeout > MAX_SEND_TIMEOUT_SECONDS:
        # a claim lasts twice the send timeout, the workflow gives a send EXECUTE_TIMEOUT_SECONDS:
        # a longer claim lets a retry start while the first send may still run
        raise RuntimeError(
            f"EXECUTOR_SEND_TIMEOUT_SECONDS must be at most {MAX_SEND_TIMEOUT_SECONDS}"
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
    rules_mode = _choice("WORKER_RULES", "off", ("off", "mock", "engine"))
    if rules_mode == "engine" and os.environ.get("ENVIRONMENT", "").strip().lower() != "local":
        raise RuntimeError(
            "WORKER_RULES=engine is allowed only with ENVIRONMENT=local: it runs the seed rules, "
            "not approved ones, and needs the rule-engine folder of a repo checkout"
        )
    npi = _npi_settings()
    _check_npi_budget(npi, send_timeout)
    # Temporal drives the cases (ADR-0010); the inbox consumer, the action executor and the
    # scheduler were removed in phase 10. WORKER_ENGINE=temporal (or the older
    # WORKER_TEMPORAL_ENABLED=true) starts the workflows; unset, the process only serves HTTP
    # (the event door, the runner page).
    # A leftover setting for a removed loop is an error, not a silent no-op: nothing would send.
    engine = os.environ.get("WORKER_ENGINE", "").strip().lower()
    if engine not in ("", "temporal"):
        raise RuntimeError(
            "WORKER_ENGINE must be temporal (or unset): the legacy engine was removed"
        )
    for removed in (
        "WORKER_CONSUMER_ENABLED",
        "WORKER_EXECUTOR_ENABLED",
        "WORKER_SCHEDULER_ENABLED",
    ):
        if _flag(removed):
            raise RuntimeError(
                f"{removed}=true: the loop was removed; set WORKER_ENGINE=temporal instead"
            )
    case_service = _service("CASE_SERVICE_URL", "CASE_SERVICE_TOKEN")
    on_temporal = engine == "temporal" or _flag("WORKER_TEMPORAL_ENABLED")
    carrier = _choice("WORKER_TIMER_CARRIER", "none", ("none", "servicebus"))
    sb_namespace = os.environ.get("WORKER_SERVICEBUS_NAMESPACE", "").strip() or None
    sb_queue = os.environ.get("WORKER_SERVICEBUS_QUEUE", "").strip() or None
    sb_connection = os.environ.get("WORKER_SERVICEBUS_CONNECTION_STRING", "").strip() or None
    environment = os.environ.get("ENVIRONMENT", "").strip().lower()
    if sb_connection and environment != "local":
        raise RuntimeError(
            "WORKER_SERVICEBUS_CONNECTION_STRING is accepted only with ENVIRONMENT=local: "
            "a deployed worker signs in to Service Bus with its managed identity"
        )
    republish = os.environ.get("WORKER_TIMER_REPUBLISH_ON_START", "false").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    if republish and carrier != "servicebus":
        raise RuntimeError(
            "WORKER_TIMER_REPUBLISH_ON_START=true needs WORKER_TIMER_CARRIER=servicebus: "
            "with no carrier there is nothing to publish to"
        )
    if carrier == "servicebus":
        if not sb_queue:
            raise RuntimeError("WORKER_TIMER_CARRIER=servicebus needs WORKER_SERVICEBUS_QUEUE")
        if not (sb_namespace or sb_connection):
            raise RuntimeError(
                "WORKER_TIMER_CARRIER=servicebus needs WORKER_SERVICEBUS_NAMESPACE "
                "(or, with ENVIRONMENT=local, WORKER_SERVICEBUS_CONNECTION_STRING)"
            )
    invitation_url, invitation_key, invitation_timeout = _invitation_service(send_timeout)
    adapters = _choice("WORKER_ADAPTERS", "off", ("off", "simulated", "manual"))
    # With no adapters and no invitation service, the executor would "send" every invitation with
    # the mock: nobody is invited and the flow carries on as if they were. Allowed on a laptop;
    # anywhere else (an unset ENVIRONMENT counts as production, ADR-0007) it must be configured.
    # ``manual`` (a person does it) and ``simulated`` (development) say plainly they are not real.
    if (
        on_temporal
        and adapters == "off"
        and not invitation_url
        and os.environ.get("ENVIRONMENT", "").strip().lower() != "local"
    ):
        raise RuntimeError(
            "INVITATION_SERVICE_URL is required when the executor is on and WORKER_ADAPTERS is "
            "off, outside ENVIRONMENT=local: the invitation would otherwise be a mock"
        )
    jobs_flag = os.environ.get("SCHEDULED_JOBS_ENABLED", "").strip().lower()
    scheduled_jobs = jobs_flag == "true"
    if jobs_flag not in ("", "true", "false"):
        # "0", "no", "off" and typos are not "false": say so, or a Schedule would stay unexplained
        log.warning("scheduled_jobs_flag_unrecognised", value=jobs_flag[:20], outcome="ignored")
    jobs_cron = _text("INACTIVE_USERS_CRON", "0 2 * * *")
    if scheduled_jobs and len(jobs_cron.split()) != 5:
        # a cron the server would refuse is found at start, not as one log line at the first connect
        raise RuntimeError("INACTIVE_USERS_CRON must be a cron of five fields, e.g. 0 2 * * *")
    auto_approve = _flag("INVITATION_AUTO_APPROVE")
    if auto_approve and adapters != "manual":
        raise RuntimeError(
            "INVITATION_AUTO_APPROVE=true only means something with WORKER_ADAPTERS=manual "
            "(in the other modes the invitation does not wait for a person)"
        )
    if auto_approve and os.environ.get("ENVIRONMENT", "").strip().lower() not in AUTO_APPROVE_ENVS:
        raise RuntimeError(
            "INVITATION_AUTO_APPROVE=true is allowed only in ENVIRONMENT=local|dev|development|qa"
        )
    return Settings(
        database_url=url,
        pool_size=_whole_number("DB_POOL_SIZE", "5"),
        service_tokens=tokens,
        case_service_url=case_service[0],
        case_service_token=case_service[1],
        service_timeout_seconds=_seconds(
            "SERVICE_TIMEOUT_SECONDS", DEFAULT_SERVICE_TIMEOUT_SECONDS
        ),
        intake_concurrency=(
            _whole_number("INTAKE_CONCURRENCY", "1") if "INTAKE_CONCURRENCY" in os.environ else None
        ),
        intake_wait_seconds=_seconds("INTAKE_WAIT_SECONDS", DEFAULT_INTAKE_WAIT_SECONDS),
        event_source_oidc=_event_source_oidc(),
        onboarding_settings_cache_seconds=_seconds("ONBOARDING_SETTINGS_CACHE_SECONDS", 10.0),
        onboarding_settings_source=_choice(
            "ONBOARDING_SETTINGS_SOURCE", "service", ("service", "defaults")
        ),
        max_payload_bytes=_whole_number("MAX_PAYLOAD_BYTES", str(DEFAULT_MAX_PAYLOAD_BYTES)),
        fallback_scan_seconds=_seconds("SCAN_FALLBACK_SECONDS", DEFAULT_FALLBACK_SCAN_SECONDS),
        enable_docs=os.environ.get("WORKER_ENABLE_DOCS", "false").strip().lower() == "true",
        console_api_enabled=console_api,
        executor_send_timeout_seconds=send_timeout,
        lookup_timeout_seconds=lookup_timeout,
        orphan_case_age_seconds=_seconds(
            "ORPHAN_CASE_AGE_SECONDS", DEFAULT_ORPHAN_CASE_AGE_SECONDS
        ),
        timer_carrier=carrier,
        servicebus_namespace=sb_namespace,
        servicebus_queue=sb_queue,
        servicebus_connection_string=sb_connection,
        timer_republish_on_start=republish,
        adapters_mode=adapters,
        rules_mode=rules_mode,
        user_service_url=user_service_url,
        user_service_token=user_service_token,
        user_service_timeout_seconds=_seconds("USER_SERVICE_TIMEOUT_SECONDS", 5.0),
        configurator_service_url=configurator_url,
        configurator_service_token=configurator_token,
        configurator_service_timeout_seconds=_seconds("CONFIGURATOR_SERVICE_TIMEOUT_SECONDS", 5.0),
        invitation_service_url=invitation_url,
        invitation_service_api_key=invitation_key,
        invitation_service_timeout_seconds=invitation_timeout,
        invitation_auto_approve=auto_approve,
        bounce_reconcile_seconds=_seconds_or_off("BOUNCE_RECONCILE_SECONDS", 300.0),
        npi=npi,
        audit=_audit_config(),
        assignment_alert_seconds=(
            _seconds("ASSIGNMENT_ALERT_SECONDS", 300.0)
            if _flag("ASSIGNMENT_ALERTS", "true")
            else 0.0
        ),
        temporal_enabled=on_temporal,
        temporal_address=_text("TEMPORAL_ADDRESS", "localhost:7233"),
        temporal_namespace=_text("TEMPORAL_NAMESPACE", "default"),
        temporal_task_queue=_text("TEMPORAL_TASK_QUEUE", "onboarding"),
        temporal_ui_url=os.environ.get("TEMPORAL_UI_URL", "").strip().rstrip("/"),
        temporal_adopt_on_start=_flag("TEMPORAL_ADOPT_ON_START", "true"),
        temporal_max_concurrent_activities=_whole_number(
            "TEMPORAL_MAX_CONCURRENT_ACTIVITIES", "10"
        ),
        temporal_tls=os.environ.get("TEMPORAL_TLS", "false").strip().lower() == "true",
        temporal_tls_ca_file=os.environ.get("TEMPORAL_TLS_CA_FILE", "").strip(),
        temporal_tls_cert_file=os.environ.get("TEMPORAL_TLS_CERT_FILE", "").strip(),
        temporal_tls_key_file=os.environ.get("TEMPORAL_TLS_KEY_FILE", "").strip(),
        temporal_api_key=os.environ.get("TEMPORAL_API_KEY", "").strip(),
        scheduled_jobs_enabled=scheduled_jobs,
        scheduled_jobs_remove_when_off=jobs_flag == "false",
        inactive_users_cron=jobs_cron,
    )
