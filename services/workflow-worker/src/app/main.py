"""Entry point of the worker.

The HTTP side: the event listener (POST /events) and the health routes. With
``WORKER_CONSUMER_ENABLED=true`` the controller side runs in the same process: it listens for the
signal the listener sends and scans the inbox table (``runtime/inbox.py``). There is no timer
poller: time arrives as events (``runtime/scheduled.py``). The sweep is not written yet.

Run with ``uvicorn app.main:create_app --factory`` (it reads DATABASE_URL and
WORKFLOW_WORKER_TOKEN from the environment).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

from fastapi import Depends, FastAPI
from onboard_logging import CorrelationMiddleware, configure_logging, get_logger, init_telemetry

from app import __version__
from app.adapters.factory import AdapterFactory, default_adapters
from app.channels import OUTBOX_CHANNEL
from app.config import Settings, get_settings
from app.db import build_engine, build_session_factory
from app.deps import require_service_token
from app.errors import register_error_handlers
from app.executor.factory import SenderFactory
from app.executor.factory import default_factory as default_senders
from app.executor.outbox import run_executor
from app.executor.services import ExecutorServices
from app.routes import (
    configurator,
    documents,
    events,
    health,
    milestones,
    outbox,
    staff,
    tasks,
)
from app.rules import default_rules
from app.runtime.actions import ActionFactory, default_factory
from app.runtime.evaluation import evaluate_onboarding
from app.runtime.inbox import Handler, run_consumer
from app.runtime.inbox_signal import InboxSignal
from app.testui import routes as testui_routes

configure_logging()
log = get_logger(__name__)

CONSUMER_STOP_TIMEOUT = 30.0


def create_app(
    settings: Settings | None = None,
    handler: Handler | None = None,
    action_factory: ActionFactory | None = None,
    sender_factory: SenderFactory | None = None,
    adapter_factory: AdapterFactory | None = None,
) -> FastAPI:
    """The app. ``handler`` is the evaluation the consumer runs for each onboarding; the default is
    ``evaluate_onboarding`` (first version: it derives the step states and marks the events
    processed). ``action_factory`` builds the prerequisite actions of an event; the default has
    every action that is written. ``sender_factory`` builds the senders of the action executor
    (``WORKER_EXECUTOR_ENABLED``); the default has every sender that is written. ``adapter_factory``
    has the operations a ``call_adapter`` action can call; the default follows ``WORKER_ADAPTERS``.
    """
    resolved = settings or get_settings()
    rules = default_rules(resolved.rules_mode)
    handler = handler or partial(evaluate_onboarding, rules=rules)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = build_engine(resolved)
        sessions = build_session_factory(engine)
        app.state.session_factory = sessions
        signal: InboxSignal | None = None
        stop = asyncio.Event()
        consumer: asyncio.Task[None] | None = None
        if resolved.consumer_enabled:
            signal = InboxSignal(resolved.listen_dsn)
            await signal.start()
            consumer = asyncio.create_task(
                run_consumer(
                    signal,
                    sessions,
                    handler,
                    fallback_seconds=resolved.fallback_scan_seconds,
                    stop=stop,
                ),
                name="inbox-consumer",
            )
        out_signal: InboxSignal | None = None
        executor: asyncio.Task[None] | None = None
        senders = sender_factory or default_senders()
        services = ExecutorServices(
            adapters=adapter_factory or default_adapters(resolved.adapters_mode),
            event_actions=app.state.action_factory,
        )
        if resolved.executor_enabled:
            out_signal = InboxSignal(resolved.listen_dsn, channel=OUTBOX_CHANNEL)
            await out_signal.start()
            executor = asyncio.create_task(
                run_executor(
                    out_signal,
                    sessions,
                    senders,
                    services,
                    fallback_seconds=resolved.executor_fallback_scan_seconds,
                    claim_timeout_seconds=resolved.executor_claim_timeout_seconds,
                    stop=stop,
                ),
                name="action-executor",
            )
        log.info(
            "worker_started",
            version=__version__,
            consumer=consumer is not None,
            executor=executor is not None,
        )
        try:
            yield
        finally:
            stop.set()
            if signal is not None:
                signal.wake()  # the consumer is waiting on it: let it see the stop flag
            if out_signal is not None:
                out_signal.wake()
            if executor is not None:
                try:
                    await asyncio.wait_for(executor, CONSUMER_STOP_TIMEOUT)
                except TimeoutError:
                    log.warning("action_executor_stop_timeout")
                    executor.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await executor
            if out_signal is not None:
                await out_signal.close()
            if consumer is not None:
                try:
                    await asyncio.wait_for(consumer, CONSUMER_STOP_TIMEOUT)
                except TimeoutError:
                    log.warning("inbox_consumer_stop_timeout")
                    consumer.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await consumer
            if signal is not None:
                await signal.close()
            await engine.dispose()
            log.info("worker_stopped")

    app = FastAPI(title="Workflow Worker", version=__version__, lifespan=lifespan)
    app.state.service_token = resolved.service_token
    app.state.max_payload_bytes = resolved.max_payload_bytes
    app.state.action_factory = action_factory or default_factory()
    app.state.rules = rules
    app.add_middleware(CorrelationMiddleware)
    init_telemetry(app)  # no-op export unless OTEL_EXPORTER_OTLP_ENDPOINT is set
    register_error_handlers(app)
    app.include_router(events.router, dependencies=[Depends(require_service_token)])
    app.include_router(tasks.router, dependencies=[Depends(require_service_token)])
    app.include_router(staff.router, dependencies=[Depends(require_service_token)])
    app.include_router(outbox.router, dependencies=[Depends(require_service_token)])
    app.include_router(milestones.router, dependencies=[Depends(require_service_token)])
    app.include_router(documents.router, dependencies=[Depends(require_service_token)])
    app.include_router(configurator.router, dependencies=[Depends(require_service_token)])
    app.include_router(health.router)
    if resolved.test_ui_enabled:
        app.include_router(testui_routes.page)
        app.include_router(testui_routes.api, dependencies=[Depends(require_service_token)])
        log.warning("test_ui_enabled")  # development only: never where real customers are
    return app
