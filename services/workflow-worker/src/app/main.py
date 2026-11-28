"""Entry point of the worker.

The HTTP side: the event listener (POST /events) and the health routes. With
``WORKER_CONSUMER_ENABLED=true`` the controller side runs in the same process: it listens for the
signal the listener sends and scans the inbox table (``runtime/inbox.py``). The timer poller, the
sweep and the executor will start from here too; they are not written yet.

Run with ``uvicorn app.main:create_app --factory`` (it reads DATABASE_URL and
WORKFLOW_WORKER_TOKEN from the environment).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from onboard_logging import CorrelationMiddleware, configure_logging, get_logger, init_telemetry

from app import __version__
from app.config import Settings, get_settings
from app.db import build_engine, build_session_factory
from app.deps import require_service_token
from app.errors import register_error_handlers
from app.routes import events, health
from app.runtime.actions import ActionFactory, default_factory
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
) -> FastAPI:
    """The app. ``handler`` is the evaluation the consumer runs for each onboarding.

    It is not written yet, so the consumer cannot be switched on without one: a consumer with no
    evaluation would count every event as a failure and give up on it. ``action_factory`` builds the
    prerequisite actions of an event; the default has every action that is written.
    """
    resolved = settings or get_settings()
    if resolved.consumer_enabled and handler is None:
        raise RuntimeError(
            "WORKER_CONSUMER_ENABLED=true needs an evaluation handler, and none is written yet"
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = build_engine(resolved)
        sessions = build_session_factory(engine)
        app.state.session_factory = sessions
        signal: InboxSignal | None = None
        stop = asyncio.Event()
        consumer: asyncio.Task[None] | None = None
        if resolved.consumer_enabled and handler is not None:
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
        log.info("worker_started", version=__version__, consumer=consumer is not None)
        try:
            yield
        finally:
            stop.set()
            if signal is not None:
                signal.wake()  # the consumer is waiting on it: let it see the stop flag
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
    app.add_middleware(CorrelationMiddleware)
    init_telemetry(app)  # no-op export unless OTEL_EXPORTER_OTLP_ENDPOINT is set
    register_error_handlers(app)
    app.include_router(events.router, dependencies=[Depends(require_service_token)])
    app.include_router(health.router)
    if resolved.test_ui_enabled:
        app.include_router(testui_routes.page)
        app.include_router(testui_routes.api, dependencies=[Depends(require_service_token)])
        log.warning("test_ui_enabled")  # development only: never where real customers are
    return app
