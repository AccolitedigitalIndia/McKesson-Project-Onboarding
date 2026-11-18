"""POST /invitations — stage a user in Okta, record it, then send the invitation.

Sequence for one email address:
  1. insert an `invitations` row (status `staged`)
  2. Okta: POST /api/v1/users?activate=false          -> user created as STAGED
  3. Okta: POST /api/v1/users/{id}/lifecycle/activate?sendEmail=true
                                                       -> Okta emails the invitee
  4. row status -> `active`

Retrying after a failure is safe: a row left `staged` (step 2 or 3 failed)
resumes where it stopped instead of creating a second Okta user. An address
whose invitation is already `active`, or that belongs to a non-staged Okta user,
answers 409.

Auth: when INTERNAL_API_KEY is set the caller must send it as `X-API-Key`.
"""

from __future__ import annotations

import hmac
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.db.models import Invitation, InvitationStatus
from app.db.session import SessionDep
from app.logging import get_logger
from app.okta.client import OktaClient, OktaError, OktaUserExistsError
from app.schemas.invitation import InvitationCreate, InvitationRead

log = get_logger(__name__)


async def require_api_key(
    request: Request, x_api_key: Annotated[str | None, Header()] = None
) -> None:
    settings: Settings = request.app.state.settings
    if settings.internal_api_key is None:
        return
    expected = settings.internal_api_key.get_secret_value().encode()
    if x_api_key is None or not hmac.compare_digest(x_api_key.encode(), expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing API key")


router = APIRouter(
    prefix="/invitations", tags=["invitations"], dependencies=[Depends(require_api_key)]
)


def _okta(request: Request) -> OktaClient:
    client: OktaClient = request.app.state.okta
    return client


def _names(body: InvitationCreate) -> tuple[str, str]:
    local_part = str(body.email).split("@", 1)[0]
    return body.first_name or local_part, body.last_name or "Invitee"


@router.post(
    "",
    response_model=InvitationRead,
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {"description": "Already invited, or the address already exists in Okta"},
        502: {"description": "Okta call failed; retry the same request"},
    },
)
async def create_invitation(
    body: InvitationCreate, request: Request, session: SessionDep
) -> Invitation:
    okta = _okta(request)
    email = str(body.email)

    row = (
        await session.execute(
            select(Invitation).where(func.lower(Invitation.email) == email.lower())
        )
    ).scalar_one_or_none()
    if row is not None and row.status == InvitationStatus.ACTIVE:
        raise HTTPException(status.HTTP_409_CONFLICT, "This email has already been invited")

    created_here = row is None
    if row is None:
        row = Invitation(email=email)
        session.add(row)
        try:
            await session.commit()
        except IntegrityError:  # a concurrent request inserted the same address
            await session.rollback()
            raise HTTPException(
                status.HTTP_409_CONFLICT, "An invitation for this email is in progress"
            ) from None

    async def discard_if_new() -> None:
        # A row we just created, with no Okta user behind it, is only noise.
        if created_here and row is not None and row.okta_user_id is None:
            await session.delete(row)
            await session.commit()

    if row.okta_user_id is None:
        first_name, last_name = _names(body)
        try:
            row.okta_user_id = await okta.create_staged_user(
                email=email, first_name=first_name, last_name=last_name
            )
        except OktaUserExistsError:
            # Either an earlier attempt created the Okta user but we lost the
            # id, or someone else owns this login. Only adopt a STAGED user.
            try:
                existing = await okta.get_user(email)
            except OktaError as exc:
                await discard_if_new()
                log.warning("okta_lookup_failed", status_code=exc.status_code, code=exc.code)
                raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Okta request failed") from exc
            if existing["status"] != "STAGED":
                await discard_if_new()
                raise HTTPException(
                    status.HTTP_409_CONFLICT, "This email already exists in Okta"
                ) from None
            row.okta_user_id = existing["id"]
        except OktaError as exc:
            await discard_if_new()
            log.warning("okta_create_failed", status_code=exc.status_code, code=exc.code)
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Okta request failed") from exc
        await session.commit()

    try:
        await okta.activate_and_send_email(row.okta_user_id)
    except OktaError as exc:
        # Row stays `staged` with its Okta id; re-POSTing retries just this step.
        log.warning("okta_activate_failed", status_code=exc.status_code, code=exc.code)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Okta request failed") from exc

    row.status = InvitationStatus.ACTIVE
    row.activated_at = datetime.now(UTC)
    await session.commit()
    log.info("invitation_sent", invitation_id=str(row.id))
    return row
