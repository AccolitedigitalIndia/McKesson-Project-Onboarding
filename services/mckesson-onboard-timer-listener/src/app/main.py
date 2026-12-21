"""Application factory.

Internal-only: nothing here is called by a browser. The service receives the timer messages the
workflow runner scheduled on Azure Service Bus and posts each to the runner's event door when it
is due (see ``app.handler``). It has no database and decides nothing about the workflow.

Startup (lifespan): configure logging, open the Service Bus receiver, start the receive loop as a
background task. ``RECEIVER_ENABLED=false`` leaves only the probes.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

import httpx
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
from app.authz import build_interceptor
from app.config import Settings, get_settings
from app.handler import deliver
from app.receiver import open_receiver, run_receiver
from app.routes.health import router as health_router

log = get_logger(__name__)

_QUIET_PATHS = ("/health", "/livez")
STOP_TIMEOUT_SECONDS = 15.0


def _log_receiver_end(task: asyncio.Task[None]) -> None:
    """The loop ends only on a stop or a crash; a crash must not be silent."""
    if not task.cancelled() and task.exception() is not None:
        log.error("receiver_crashed", exc_info=task.exception())


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved = settings or get_settings()
        os.environ.setdefault("SERVICE_NAME", resolved.service_name)
        os.environ.setdefault("ENVIRONMENT", resolved.environment)
        os.environ.setdefault("APP_VERSION", __version__)
        os.environ.setdefault(
            "LOG_FORMAT", "console" if resolved.log_format == "pretty" else "json"
        )
        configure_logging(resolved.log_level)
        app.state.settings = resolved
        app.state.receiver_task = None
        stop = asyncio.Event()
        http = httpx.AsyncClient()
        close_receiver = None
        # Everything that can fail at start-up is inside the try, so the client is closed and a
        # half-opened receiver is cleaned up whatever raises (the app then does not start).
        try:
            if resolved.receiver_enabled:
                receiver, reschedule, close_receiver = await open_receiver(resolved)
                app.state.receiver_task = asyncio.create_task(
                    run_receiver(
                        receiver,
                        partial(deliver, http=http, settings=resolved),
                        stop,
                        reschedule=reschedule,
                    ),
                    name="timer-receiver",
                )
                app.state.receiver_task.add_done_callback(_log_receiver_end)
            log.info("startup", version=__version__, environment=resolved.environment)
            yield
        finally:
            stop.set()
            task = app.state.receiver_task
            if task is not None:
                try:
                    await asyncio.wait_for(task, STOP_TIMEOUT_SECONDS)
                except TimeoutError:
                    log.warning("receiver_stop_timeout")
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                except Exception as exc:
                    # the loop crashed earlier and ``_log_receiver_end`` logged why; say that
                    # stopping found it so (never a silent except)
                    log.warning("receiver_ended_with_error", error_type=type(exc).__name__)
            if close_receiver is not None:
                await close_receiver()
            await http.aclose()
            log.info("shutdown")

    app = FastAPI(
        title="Timer Listener",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(CorrelationMiddleware, quiet_paths=_QUIET_PATHS)
    register_access_denied_handler(app)
    init_telemetry(app)
    app.router.dependencies.append(Depends(build_interceptor()))
    app.include_router(health_router)
    assert_routes_declared(app, docs_ok=False)
    return app


app = create_app()
