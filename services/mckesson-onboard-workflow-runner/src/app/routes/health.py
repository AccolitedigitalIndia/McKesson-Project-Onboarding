"""/health (liveness) and /ready (the database answers)."""

from __future__ import annotations

from authz_core import public
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from mckesson_logging import get_logger
from sqlalchemy import text

log = get_logger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health")
@public
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
@public
async def ready(request: Request) -> JSONResponse:
    try:
        async with request.app.state.session_factory() as session:
            await session.execute(text("SELECT 1"))
    except Exception:  # any failure means "not ready"; the reason is not exposed
        log.warning("readiness_check_failed")
        return JSONResponse({"status": "not_ready"}, status_code=503)
    # Temporal being away does not make the pod not ready: the event door must keep storing events
    # (the bridge wakes them when the server is back). It is shown so an outage is visible.
    body = {"status": "ready"}
    if request.app.state.temporal_settings.temporal_enabled:
        body["temporal"] = "up" if request.app.state.temporal_up else "down"
    return JSONResponse(body)
