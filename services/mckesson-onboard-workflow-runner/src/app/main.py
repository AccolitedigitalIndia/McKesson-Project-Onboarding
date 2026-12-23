"""Entry point of the worker.

The HTTP side: the event listener (POST /events) and the health routes. With
``WORKER_ENGINE=temporal`` the Temporal side runs in the same process (``app/temporal/``): the
worker for the workflows and activities, and the bridge that wakes a case's workflow when an event
is stored. Time arrives as events, kept as timers by the workflow (ADR-0010).

Run with ``uvicorn app.main:create_app --factory`` (it reads DATABASE_URL and
WORKFLOW_RUNNER_TOKEN from the environment).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import httpx
from audit_core import assert_audited_routes_declared
from authz_core import assert_routes_declared
from fastapi import Depends, FastAPI
from mckesson_logging import (
    CorrelationMiddleware,
    configure_logging,
    get_logger,
    init_telemetry,
    register_access_denied_handler,
)

from app import __version__
from app.adapters.factory import AdapterFactory, default_adapters
from app.adapters.live import LiveAdapters
from app.adapters.npi.connector import build_npi_connector
from app.carriers.servicebus import open_carrier
from app.clients import ServiceClients
from app.config import Settings, get_settings
from app.config_client import ConfigCatalog, ConfiguratorServiceClient
from app.config_client import use as use_catalog
from app.console import routes as console_routes
from app.db import build_engine, build_session_factory
from app.deps import staff_permissions
from app.errors import register_error_handlers
from app.executor.factory import SenderFactory
from app.executor.factory import default_factory as default_senders
from app.executor.outbox import run_missing_staff_tasks
from app.executor.services import ExecutorServices
from app.guard import build_interceptor
from app.identity import UserDirectory, UserServiceClient
from app.identity import use as use_identity
from app.invitation_client import InvitationClient
from app.mocks import set_live
from app.routes import (
    case_actions,
    case_queue,
    case_views,
    documents,
    events,
    health,
    invitation_bounces,
    milestones,
    outbox,
    staff,
    tasks,
    timer_events,
)
from app.rules import default_rules
from app.runtime.actions import ActionFactory, default_factory
from app.runtime.bounces import run_bounce_reconciler
from app.runtime.evaluation import evaluate_onboarding
from app.runtime.inbox import Handler
from app.runtime.scheduled import republish_scheduled
from app.task_types import run_assignment_alerts
from app.temporal.job_activities import JobActivities
from app.temporal.models import run_url
from app.temporal.runner_activities import Activities
from app.temporal.service import run_temporal

if TYPE_CHECKING:
    from integration_storage import BlobExchangeSink

configure_logging()
log = get_logger(__name__)

CONSUMER_STOP_TIMEOUT = 30.0


def create_app(
    settings: Settings | None = None,
    handler: Handler | None = None,
    action_factory: ActionFactory | None = None,
    sender_factory: SenderFactory | None = None,
    adapter_factory: AdapterFactory | None = None,
    service_clients: ServiceClients | None = None,
    identity: UserDirectory | None = None,
    catalog: ConfigCatalog | None = None,
) -> FastAPI:
    """The app. ``handler`` is the evaluation the consumer runs for each onboarding; the default is
    ``evaluate_onboarding`` (first version: it derives the step states and marks the events
    processed). ``action_factory`` builds the prerequisite actions of an event; the default has
    every action that is written. ``sender_factory`` builds the senders of the action executor
    (``WORKER_EXECUTOR_ENABLED``); the default has every sender that is written. ``adapter_factory``
    has the operations a ``call_adapter`` action can call; the default follows ``WORKER_ADAPTERS``.
    ``identity`` is everything the runner knows of people and tenants (the customer tenant and its
    contact, tenant names, who holds a role, a person's permissions); the default is the HTTP client
    of the user-service (``USER_SERVICE_URL``, ``USER_SERVICE_TOKEN``): the runner never reads or
    writes onboard.*. ``catalog`` is the workflow definition and the catalogues; the default is the
    HTTP client of the configurator-service (``CONFIGURATOR_SERVICE_URL``,
    ``CONFIGURATOR_SERVICE_TOKEN``): the runner never reads or writes ``config.*``
    """
    resolved = settings or get_settings()
    clients = service_clients or ServiceClients.from_settings(resolved)
    rules = default_rules(resolved.rules_mode)
    handler = handler or partial(
        evaluate_onboarding, rules=rules, settings_source=clients.settings_source
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = build_engine(resolved)
        sessions = build_session_factory(engine)
        app.state.session_factory = sessions
        users: UserServiceClient | None = None
        if identity is not None:
            use_identity(identity)
        elif resolved.user_service_url:
            users = UserServiceClient.from_config(
                base_url=resolved.user_service_url,
                service_token=resolved.user_service_token,
                timeout_seconds=resolved.user_service_timeout_seconds,
            )
            use_identity(users)
        configurator: ConfiguratorServiceClient | None = None
        if catalog is not None:
            use_catalog(catalog)
        elif resolved.configurator_service_url:
            configurator = ConfiguratorServiceClient.from_config(
                base_url=resolved.configurator_service_url,
                service_token=resolved.configurator_service_token,
                timeout_seconds=resolved.configurator_service_timeout_seconds,
            )
            use_catalog(configurator)
        stop = asyncio.Event()
        senders = sender_factory or default_senders()
        # where a scheduled event waits until it is due (none: Temporal's timers and the rows do),
        # and the invitation service the invite_user sender calls (unset: the mock)
        timers, close_timers = await open_carrier(resolved)
        invitations = (
            InvitationClient(
                resolved.invitation_service_url,
                resolved.invitation_service_api_key,
                timeout_seconds=resolved.invitation_service_timeout_seconds,
            )
            if resolved.invitation_service_url
            else None
        )
        # the systems called for real: one HTTP client, owned here and closed at shutdown
        live_http: httpx.AsyncClient | None = None
        archive: BlobExchangeSink | None = None  # the exchange archive (ADR-0011 D8), when on
        live = LiveAdapters()
        if resolved.npi.live and adapter_factory is None:
            live_http = httpx.AsyncClient(follow_redirects=False)
            if resolved.audit.enabled:
                # imported here: the Azure SDK is only needed when the archive is on
                from integration_storage import BlobExchangeSink

                archive = BlobExchangeSink(resolved.audit)
                archive.start()
            try:
                live = LiveAdapters(
                    npi=build_npi_connector(
                        resolved.npi, live_http, audit=resolved.audit, sink=archive
                    )
                )
            except BaseException:
                # a start that fails must not leave the client or the uploader running
                await live_http.aclose()
                if archive is not None:
                    await archive.aclose()
                raise
            log.info(
                "live_adapter_enabled",
                adapter="npi",
                host=urlsplit(resolved.npi.base_url).hostname,
                api_version=resolved.npi.api_version,
            )
        services = ExecutorServices(
            adapters=adapter_factory
            or default_adapters(
                resolved.adapters_mode,
                clients,
                live,
                lookup_timeout_seconds=resolved.lookup_timeout_seconds,
            ),
            event_actions=app.state.action_factory,
            timers=timers,
            invitations=invitations,
            auto_approve_invitation=resolved.invitation_auto_approve,
            settings_source=clients.settings_source,
            send_timeout_seconds=resolved.executor_send_timeout_seconds,
        )
        set_live(services.adapters.live_operations)  # the page must not call these mocks
        temporal: asyncio.Task[None] | None = None
        if resolved.temporal_enabled:
            # Temporal runs the evaluation, the sends and the timers (ADR-0010): the workflow of
            # each case drives the same controller and sender code through these activities
            activities = Activities(
                sessions,
                handler,
                senders,
                services,
                send_timeout_seconds=resolved.executor_send_timeout_seconds,
            )
            temporal = asyncio.create_task(
                run_temporal(
                    resolved,
                    stop,
                    sessions,
                    [
                        *activities.all(),
                        *JobActivities(sessions, enabled=resolved.scheduled_jobs_enabled).all(),
                    ],
                    on_client=lambda c: setattr(app.state, "temporal_client", c),
                    on_state=lambda up: setattr(app.state, "temporal_up", up),
                ),
                name="temporal-worker",
            )
        elif os.environ.get("ENVIRONMENT", "").strip().lower() != "local":
            # Nothing evaluates, sends or times the cases without Temporal (ADR-0010): say so loudly
            log.error(
                "worker_engine_off",
                detail="WORKER_ENGINE is not temporal: events are stored, not processed",
            )
        reconciler: asyncio.Task[None] | None = None
        if resolved.bounce_reconcile_seconds > 0:
            # a bounce the BFF recorded but could not pass on (the runner was down) still reaches
            # its case: Okta never sends it again
            reconciler = asyncio.create_task(
                run_bounce_reconciler(
                    sessions,
                    app.state.action_factory,
                    every_seconds=resolved.bounce_reconcile_seconds,
                    stop=stop,
                ),
                name="bounce-reconciler",
            )
        alerts: asyncio.Task[None] | None = None
        if resolved.assignment_alert_seconds > 0:
            alerts = asyncio.create_task(
                run_assignment_alerts(sessions, stop, resolved.assignment_alert_seconds),
                name="assignment-alerts",
            )
        missing_tasks = asyncio.create_task(
            run_missing_staff_tasks(sessions, stop, 60), name="missing-staff-tasks"
        )
        log.info(
            "worker_started",
            version=__version__,
            temporal=temporal is not None,
            bounce_reconciler=reconciler is not None,
        )
        try:
            if resolved.timer_republish_on_start:
                # inside the try, so a failure still closes the carrier and the engine; bounded
                await republish_scheduled(sessions, timers)
            yield
        finally:
            stop.set()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(missing_tasks, CONSUMER_STOP_TIMEOUT)
            if alerts is not None:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await asyncio.wait_for(alerts, CONSUMER_STOP_TIMEOUT)
            if temporal is not None:
                try:
                    await asyncio.wait_for(temporal, CONSUMER_STOP_TIMEOUT)
                except TimeoutError:
                    log.warning("temporal_worker_stop_timeout")
                    temporal.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await temporal
                except Exception:
                    # a worker that never connected ends with its error: the app still stops
                    log.exception("temporal_worker_failed")
            if reconciler is not None:
                try:
                    await asyncio.wait_for(reconciler, CONSUMER_STOP_TIMEOUT)
                except TimeoutError:
                    log.warning("bounce_reconciler_stop_timeout")
                    reconciler.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await reconciler
            await close_timers()
            if invitations is not None:
                await invitations.aclose()
            if live_http is not None:
                await live_http.aclose()
            if archive is not None:
                await archive.aclose()
            # the module-level clients are reset whoever made them (an injected one too), so an app
            # that stops leaving no stale client for the next one in the same process
            if users is not None or identity is not None:
                use_identity(None)
            if users is not None:
                await users.aclose()
            if configurator is not None or catalog is not None:
                use_catalog(None)
            if configurator is not None:
                await configurator.aclose()
            await engine.dispose()
            await clients.aclose()
            log.info("worker_stopped")

    # The built-in docs routes are open to anyone, so they are off unless asked for.
    docs = resolved.enable_docs
    app = FastAPI(
        title="Workflow Runner",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.service_tokens = dict(resolved.service_tokens)
    app.state.event_source_oidc = resolved.event_source_oidc
    app.state.console_api_enabled = resolved.console_api_enabled
    app.state.permission_loader = staff_permissions  # tests replace it
    app.state.max_payload_bytes = resolved.max_payload_bytes
    app.state.intake_slots = asyncio.Semaphore(resolved.intake_slots)
    app.state.intake_wait_seconds = resolved.intake_wait_seconds
    app.state.action_factory = action_factory or default_factory(clients)
    app.state.service_clients = clients
    app.state.rules = rules
    app.state.temporal_up = False  # whether the Temporal worker is connected and running
    app.state.temporal_client = None  # set once the Temporal worker has connected
    app.state.temporal_settings = resolved
    app.state.temporal_run_url = (
        partial(run_url, resolved.temporal_ui_url, resolved.temporal_namespace)
        if resolved.temporal_enabled
        else (lambda _case: None)
    )
    app.add_middleware(CorrelationMiddleware)
    init_telemetry(app)  # no-op export unless OTEL_EXPORTER_OTLP_ENDPOINT is set
    register_error_handlers(app)
    register_access_denied_handler(app)  # a 403 carries the standard envelope and its reference
    # The interceptor runs before every route and refuses one that declared nothing. It is added
    # before any route, because a router copies the app's dependencies when a route is added.
    app.router.dependencies.append(Depends(build_interceptor()))
    app.include_router(events.router)
    app.include_router(invitation_bounces.router)
    app.include_router(timer_events.router)
    app.include_router(tasks.router)
    app.include_router(staff.router)
    app.include_router(outbox.router)
    app.include_router(milestones.router)
    app.include_router(case_queue.router)
    app.include_router(case_views.router)
    app.include_router(case_actions.router)
    app.include_router(documents.router)
    app.include_router(health.router)
    if resolved.console_api_enabled:
        app.include_router(console_routes.api)
        log.warning("console_api_enabled")  # development only: never where real customers are
    # Refuse to start with a route the interceptor cannot cover (undeclared, a mounted app...).
    assert_routes_declared(app, docs_ok=docs)
    assert_audited_routes_declared(app)
    return app
