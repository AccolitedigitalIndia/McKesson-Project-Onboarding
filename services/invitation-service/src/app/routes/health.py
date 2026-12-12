"""Health endpoints.

`GET /health` — readiness: this process *and* the user-service it depends on. 200 only when the
user-service's `/ready` answers; 503 otherwise, so probes and the deploy smoke test treat a service
that cannot reach the user-service as not ready. Wire it as the **readiness** / startup probe.

`GET /livez` — liveness: the process is up and serving, no outgoing call. Wire *this* as the
liveness probe. If liveness checked the user-service, an outage there would make the orchestrator
restart every replica, which fixes nothing.
"""

from __future__ import annotations

from typing import Any, Literal

from authz_core import public
from fastapi import APIRouter, Request, Response, status
from mckesson_logging import get_logger
from pydantic import BaseModel

from app import __version__
from app.user_service import UserServiceClient

router = APIRouter(tags=["health"])
log = get_logger(__name__)


class HealthResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    version: str
    user_service: Literal["ok", "unreachable"]


class LivenessResponse(BaseModel):
    status: Literal["ok"]
    version: str


_RESPONSES: dict[int | str, dict[str, Any]] = {
    503: {"model": HealthResponse, "description": "User service unreachable"},
}


@router.get("/health", response_model=HealthResponse, responses=_RESPONSES)
@public
async def health(request: Request, response: Response) -> HealthResponse:
    user_service: UserServiceClient = request.app.state.user_service
    if await user_service.is_ready():
        return HealthResponse(status="ok", version=__version__, user_service="ok")

    log.warning("health_check_failed", component="user_service")
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(status="unavailable", version=__version__, user_service="unreachable")


@router.get("/livez", response_model=LivenessResponse)
@public
async def livez() -> LivenessResponse:
    return LivenessResponse(status="ok", version=__version__)
