"""Health endpoints.

`GET /health` — readiness: process *and* database. 200 only when PostgreSQL
answers `SELECT 1` within `DB_CONNECT_TIMEOUT_SECONDS`; 503 otherwise, so
probes and the deploy smoke test treat a service that cannot reach its
database as not ready. Wire it as the **readiness** / startup probe.

`GET /livez` — liveness: the process is up and serving, no database call.
Wire *this* as the liveness probe. If liveness checked the database, a
database outage would make the orchestrator restart every replica, which
fixes nothing and slows recovery.

The probe uses its own unpooled engine (`app.state.probe_engine`) so a
saturated request pool can't make a healthy database look unreachable.
Responses never include driver error text (hostnames, usernames); the
failure's exception class goes to the log.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine

from app import __version__
from app.config import Settings
from app.db.engine import check_database
from app.logging import get_logger

router = APIRouter(tags=["health"])
log = get_logger(__name__)


class HealthResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    version: str
    database: Literal["ok", "unreachable"]


class LivenessResponse(BaseModel):
    status: Literal["ok"]
    version: str


_RESPONSES: dict[int | str, dict[str, Any]] = {
    503: {"model": HealthResponse, "description": "Database unreachable"},
}


@router.get("/health", response_model=HealthResponse, responses=_RESPONSES)
async def health(request: Request, response: Response) -> HealthResponse:
    engine: AsyncEngine = request.app.state.probe_engine
    settings: Settings = request.app.state.settings
    failure = await check_database(engine, settings.db_connect_timeout_seconds)
    if failure is None:
        return HealthResponse(status="ok", version=__version__, database="ok")

    log.warning("health_check_failed", component="database", error_type=failure)
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(status="unavailable", version=__version__, database="unreachable")


@router.get("/livez", response_model=LivenessResponse)
async def livez() -> LivenessResponse:
    return LivenessResponse(status="ok", version=__version__)
