"""POST /invitations: invite a person (Okta staging + email), record an `invited` user.

Sequence for one email address:
  1. Okta: POST /api/v1/users?activate=false          -> user created as STAGED
  2. Okta: POST /api/v1/users/{id}/lifecycle/activate?sendEmail=true
       -> Okta emails the invitee (status PROVISIONED)
  3. onboard.user row (+ user_addon_info) -> status `invited`

The row turns `active` later, on the person's first sign-in to the customer app (bff-customer,
GET /me).

Retrying after a failure is safe. Nothing is written to the database until the email has been sent,
and Okta is looked up by login, so a retry adopts the Okta user the failed attempt created (STAGED:
activate it; PROVISIONED: re-send the email). An address that is already `active`, or that belongs
to an Okta user in any other state, answers 409.

Auth: when INTERNAL_API_KEY is set the caller must send it as `X-API-Key`.
"""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from mckesson_db.constants import UserStatus
from mckesson_db.models import User
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.db.session import SessionDep
from app.logging import get_logger
from app.okta.client import OktaClient, OktaError, OktaUserExistsError
from app.repositories.users import UserRepository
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


def _okta_failed(event: str, exc: OktaError) -> HTTPException:
    log.warning(event, status_code=exc.status_code, code=exc.code)
    return HTTPException(status.HTTP_502_BAD_GATEWAY, "Okta request failed")


@router.post(
    "",
    response_model=InvitationRead,
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {"description": "Already signed up, or the address already exists in Okta"},
        502: {"description": "Okta call failed; retry the same request"},
    },
)
async def create_invitation(body: InvitationCreate, request: Request, session: SessionDep) -> User:
    okta = _okta(request)
    settings: Settings = request.app.state.settings
    email = str(body.email)
    users = UserRepository(session)

    existing = await users.get_external_by_email(email)
    if existing is not None and existing.status != UserStatus.INVITED:
        raise HTTPException(status.HTTP_409_CONFLICT, "This email already has an account")

    first_name, last_name = _names(body)
    resend = False
    try:
        okta_user_id = await okta.create_staged_user(
            email=email, first_name=first_name, last_name=last_name
        )
    except OktaUserExistsError:
        # An earlier attempt created the Okta user, or someone else owns this login.
        try:
            found = await okta.get_user(email)
        except OktaError as exc:
            raise _okta_failed("okta_lookup_failed", exc) from exc
        if found["status"] not in ("STAGED", "PROVISIONED"):
            raise HTTPException(
                status.HTTP_409_CONFLICT, "This email already exists in Okta"
            ) from None
        okta_user_id = found["id"]
        resend = found["status"] == "PROVISIONED"
    except OktaError as exc:
        raise _okta_failed("okta_create_failed", exc) from exc

    try:
        if resend:
            await okta.resend_activation(okta_user_id)
        else:
            await okta.activate_and_send_email(okta_user_id)
    except OktaError as exc:
        # Nothing recorded yet; re-POSTing retries from the Okta lookup above.
        raise _okta_failed("okta_activate_failed", exc) from exc

    try:
        user = await users.mark_invited(
            email=email,
            display_name=f"{first_name} {last_name}".strip(),
            tenant_uid=settings.default_tenant_uid,
            okta_status="PROVISIONED",
        )
    except IntegrityError:
        await session.rollback()
        log.error("invited_user_not_saved", reason="integrity_error")
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Invitation sent but the user could not be recorded; retry the same request",
        ) from None
    log.info("invitation_sent", user_uid=str(user.uid))
    return user
