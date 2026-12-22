"""Documents: the customer uploads one (a MOCK of the upload and the virus scan).

``POST /documents/upload`` is what the upload link of a "Upload <document>" task points at. In the
real system the customer portal would take the file, store it and have it scanned. Here the file is
only a name, and the call plays all three parts, in one transaction:

1. ``portal.document.uploaded``: the document is kept as a new version, scan and check pending;
2. the open requests for that document are completed (outcome ``uploaded``);
3. the scan: ``document_ai.document.checked`` with the status ``clean``, or ``infected`` if the file
   name contains ``virus`` or ``infected`` (SIMULATED).

The controller then sees the document clean and queues the check. TODO(upload): a real upload
endpoint in the customer API, file storage, and a real scan; they raise these same events.
Nothing here logs a file name.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Request
from mckesson_db.access import TenantScope
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import BFF_INTERNAL
from app.db import get_session
from app.deps import Actor, needs_any, required_scope
from app.errors import ApiError
from app.permissions import ACT
from app.repository.documents import DocumentRepository
from app.repository.intake import IntakeRepository
from app.repository.tasks import TaskRepository
from app.runtime.actions import ActionFactory
from app.runtime.intake import accept_event
from app.schemas import KEY, EventIn, Subject
from app.visibility import build_viewer, case_visible

log = get_logger(__name__)
router = APIRouter(tags=["documents"])
Session = Annotated[AsyncSession, Depends(get_session)]

UPLOADED_EVENT = "portal.document.uploaded"
CHECKED_EVENT = "document_ai.document.checked"
INFECTED_WORDS = ("virus", "infected")


LOCAL_UPLOADER = "local runner (no sign-in)"  # the upload of a call with no person behind it


class UploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    onboarding_id: uuid.UUID
    document_type: str = Field(pattern=KEY, max_length=60)
    file_name: str = Field(min_length=1, max_length=200, pattern=r"^[^/\\]+$")
    # accepted for older callers, never stored: who uploaded is the signed-in person (or, for the
    # local Runner with no sign-in, a fixed label), not what the body says
    actor: str = Field(default="customer", min_length=1, max_length=200)


class Uploaded(BaseModel):
    onboarding_id: uuid.UUID
    document_type: str
    version_no: int
    scan: str
    requests_completed: int


@router.post("/documents/upload", response_model=Uploaded, status_code=201)
@trusted_service_for(BFF_INTERNAL)
async def upload(
    body: UploadIn,
    request: Request,
    session: Session,
    scope: Annotated[TenantScope, Depends(required_scope)],
    person: Annotated[Actor | None, Depends(needs_any(*ACT))],
) -> Uploaded:
    # who uploaded: the signed-in person, never what the body says (the local Runner has none)
    uploader = person.name if person is not None and person.name else LOCAL_UPLOADER
    intake = IntakeRepository(session)
    case = await intake.case_by_uid(body.onboarding_id)
    owner = await intake.owning_tenant_uid(case.uid) if case is not None else None
    if case is None or owner is None or not scope.allows(owner):
        # the same answer for a case that is not there and one the caller's tenants may not see
        if case is not None:
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="upload_case_out_of_scope",
            )
        raise ApiError(404, "onboarding_not_found", "No such onboarding")
    # Inside the tenant scope the caller's roles still decide (app.visibility): a department
    # specialist who has no task on this case may not upload to it, or close its document tasks.
    viewer = await build_viewer(session, person, scope)
    if not await case_visible(session, case.uid, viewer):
        log.info(
            "access_denied",
            category="security",
            outcome="denied",
            reason="case_not_visible",
            onboarding_id=str(case.uid),
        )
        raise ApiError(404, "onboarding_not_found", "No such onboarding")
    if await DocumentRepository(session).type_uid(body.document_type) is None:
        raise ApiError(422, "unknown_document_type", "No document type has this key")
    factory: ActionFactory = request.app.state.action_factory
    subject = Subject(onboarding_id=body.onboarding_id)
    nonce = uuid.uuid4()
    data = {"document_type": body.document_type}

    await accept_event(
        intake,
        EventIn(
            event_type=UPLOADED_EVENT,
            dedupe_key=f"upload:{nonce}",
            subject=subject,
            actor=uploader,
            data={**data, "file_name": body.file_name},
        ),
        factory,
        commit=False,
        caller_kind="scoped_person",
        description=f"{uploader} uploaded {body.document_type} (a mock upload)",
    )
    completed = await TaskRepository(session).complete_document_requests(
        body.onboarding_id, body.document_type, uploader
    )
    scan = "infected" if any(w in body.file_name.lower() for w in INFECTED_WORDS) else "clean"
    await accept_event(
        intake,
        EventIn(
            event_type=CHECKED_EVENT,
            dedupe_key=f"scan:{nonce}",
            subject=subject,
            status=scan,
            actor="virus scan (simulated)",
            data=data,
        ),
        factory,
        commit=False,
        caller_kind="system",
        description=f"Virus scan of {body.document_type}: {scan} (simulated)",
    )
    version = next(
        (
            d.version_no
            for d in await DocumentRepository(session).current(body.onboarding_id)
            if d.key == body.document_type
        ),
        0,
    )
    await session.commit()
    log.info(
        "document_uploaded",
        onboarding_case_uid=str(body.onboarding_id),
        document_type=body.document_type,
        version_no=version,
        scan=scan,
        requests_completed=completed,
    )
    return Uploaded(
        onboarding_id=body.onboarding_id,
        document_type=body.document_type,
        version_no=version,
        scan=scan,
        requests_completed=completed,
    )
