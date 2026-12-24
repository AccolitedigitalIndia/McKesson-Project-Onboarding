"""Health endpoints.

`GET /health` is readiness: this process and the ClamAV daemon behind it. It is 503 while clamd is
unreachable (or still loading its signatures at start-up), so the customer API is not sent traffic
it would have to refuse.

`GET /livez` is liveness: the process is up, with no outgoing call. If liveness checked clamd, a
slow signature load would make the orchestrator restart this pod for nothing.
"""

from __future__ import annotations

from typing import Literal

from authz_core import public
from fastapi import APIRouter, Request, Response, status
from mckesson_logging import get_logger
from pydantic import BaseModel

from app import __version__
from app.clamd import ClamdClient

router = APIRouter(tags=["health"])
log = get_logger(__name__)


class HealthResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    version: str
    clamd: Literal["ok", "unreachable"]


class LivenessResponse(BaseModel):
    status: Literal["ok"]
    version: str


@router.get("/health", response_model=HealthResponse)
@public
async def health(request: Request, response: Response) -> HealthResponse:
    clamd: ClamdClient = request.app.state.clamd
    if await clamd.ping():
        return HealthResponse(status="ok", version=__version__, clamd="ok")
    log.warning("health_check_failed", component="clamd")
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(status="unavailable", version=__version__, clamd="unreachable")


@router.get("/livez", response_model=LivenessResponse)
@public
async def livez() -> LivenessResponse:
    return LivenessResponse(status="ok", version=__version__)
