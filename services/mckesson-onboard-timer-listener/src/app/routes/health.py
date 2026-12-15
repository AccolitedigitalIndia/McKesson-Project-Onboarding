"""Probes: /livez (the process is up) and /health (serving; says whether the receiver runs)."""

from __future__ import annotations

from typing import Literal

from authz_core import public
from fastapi import APIRouter, Request
from pydantic import BaseModel

from app import __version__

router = APIRouter(tags=["health"])


class LivenessResponse(BaseModel):
    status: Literal["ok"]
    version: str


class HealthResponse(LivenessResponse):
    receiver: Literal["running", "off", "stopped"]


@router.get("/livez", response_model=LivenessResponse)
@public
async def livez() -> LivenessResponse:
    return LivenessResponse(status="ok", version=__version__)


@router.get("/health", response_model=HealthResponse)
@public
async def health(request: Request) -> HealthResponse:
    task = getattr(request.app.state, "receiver_task", None)
    state: Literal["running", "off", "stopped"] = (
        "off" if task is None else "stopped" if task.done() else "running"
    )
    return HealthResponse(status="ok", version=__version__, receiver=state)
