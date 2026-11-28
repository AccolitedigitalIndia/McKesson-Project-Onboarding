"""The test screen: the page, and the read APIs behind it.

For local development and testing only (``WORKER_TEST_UI=true``). The page is a static file and
holds no secret: it asks for the service token and sends it with each call. Firing an event is
a plain ``POST /events`` from the page, so it goes through the same door as every other event.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.repository.view import ViewRepository
from app.testui import service
from app.testui.schemas import (
    EventType,
    InboxItem,
    StartOptions,
    WorkflowDetail,
    WorkflowItem,
)

STATIC = Path(__file__).parent / "static"

page = APIRouter(tags=["test-ui"], include_in_schema=False)
api = APIRouter(prefix="/test-ui/api", tags=["test-ui"])

Session = Annotated[AsyncSession, Depends(get_session)]


@page.get("/test-ui")
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@api.get("/workflows", response_model=list[WorkflowItem])
async def workflows(session: Session) -> list[WorkflowItem]:
    """The active onboardings, newest first."""
    return await service.list_workflows(ViewRepository(session))


@api.get("/workflows/{onboarding_id}", response_model=WorkflowDetail)
async def workflow(onboarding_id: uuid.UUID, session: Session) -> WorkflowDetail:
    """Where the onboarding stands (each step) and which events it is waiting for."""
    return await service.workflow_detail(ViewRepository(session), onboarding_id)


@api.get("/event-types", response_model=list[EventType])
async def event_types(session: Session) -> list[EventType]:
    """Every event type, with the statuses it takes and the actions it runs before it is stored."""
    return await service.list_event_types(ViewRepository(session))


@api.get("/start-options", response_model=StartOptions)
async def start_options(session: Session) -> StartOptions:
    """What the page needs to start an onboarding: the start event type and the customer types."""
    return await service.start_options(ViewRepository(session))


@api.get("/inbox", response_model=list[InboxItem])
async def inbox(
    session: Session, onboarding_id: Annotated[uuid.UUID | None, Query()] = None
) -> list[InboxItem]:
    """The latest events received, all or for one onboarding."""
    return await service.list_inbox(ViewRepository(session), onboarding_id)
