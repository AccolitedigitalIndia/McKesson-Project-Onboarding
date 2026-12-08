"""POST /invitationService: invite a person: record an `invited` user, then Okta emails them.

Sequence for one email address:
  0. The body must name the tenant by `tenant_uid` OR `tenant_code`, and only one (422 otherwise,
     before anything below runs). `is_primary` (default false) is stored on user_addon_info.
  1. user-service: GET /users?email=...   -> already a user? (an `invited` one is a re-send)
  2. user-service: POST /users (status `invited`)  -> the person is recorded; the user-service
     resolves a tenant code, checks the tenant (a customer tenant) and one-external-user-per-email
  3. Okta: POST /api/v1/users?activate=false          -> user created as STAGED
  3b. user-service: PATCH /users/{uid}/okta -> okta_user_id, okta_status stored (502 on failure)
  4. Okta: POST /api/v1/users/{id}/lifecycle/activate?sendEmail=true
       -> Okta emails the invitee (status PROVISIONED)
  4b. user-service: PATCH /users/{uid}/okta -> okta_status PROVISIONED (a failure is only logged)
  4c. user-service: DELETE /users/{uid}/invitation-bounce, only when Okta had reported the previous
      invitation email as bounced (MPL-348; a failure is only logged)

An address that already has a user (invited or active) is not invited again: step 1 finds it and
the requested tenant is linked instead (user-service POST /users/{uid}/tenants), with no Okta call
and no email. Already a member: nothing changes (200, `outcome` already_linked). Linked: 200,
`outcome` linked, and the user's `tenant_uids` hold every tenant. A non-primary user cannot have a
second tenant (409 `not_primary`); a disabled one is refused (409 `account_disabled`). A pending
(`invited`) user asked for the tenant they already have is a re-send, as below.

The user row turns `active` later, on the person's first sign-in to the customer app
(bff-customer, GET /me).

This service never touches the database; `onboard.user` belongs to the user-service. Recording the
person first means a bad tenant is rejected (422) before anything is sent to Okta. If an Okta call
then fails, the user stays `invited` and the answer is 502; sending the same request again resumes:
it finds the `invited` user and the Okta user the failed attempt created (STAGED: activate it;
PROVISIONED: re-send the email). An address that already has an account answers 409.

Auth: a trusted internal caller only (`@trusted_service`): the shared interceptor needs
`X-API-Key` to equal INTERNAL_API_KEY; with no key configured every call is refused, except when
ENVIRONMENT is `local` (see app/authz.py).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Literal

from authz_core import trusted_service
from fastapi import APIRouter, HTTPException, Request, Response, status
from okta_client import OktaError, OktaUserExistsError, OktaUsersApiClient
from onboard_logging import get_logger

from app.schemas.invitation import (
    InvitationCreate,
    InvitationRead,
    InvitationResend,
    RecoveryState,
    RecoveryStateRequest,
)
from app.user_service import (
    AlreadyMemberError,
    InvalidTenantError,
    NotPrimaryError,
    UserExistsError,
    UserRecord,
    UserServiceClient,
    UserServiceError,
)

log = get_logger(__name__)

INVITED = "invited"
ACTIVE = "active"
ALREADY_ACTIVE = "already_active"

Outcome = Literal["created", "linked", "already_linked"]


router = APIRouter(prefix="/invitationService", tags=["invitations"])

# One request per address at a time inside this process, so two simultaneous requests do not both
# create the Okta user and both send the email. (With several replicas the user-service's unique
# email index still stops a duplicate user; at worst a second activation email is sent.)
_locks: dict[str, tuple[asyncio.Lock, int]] = {}  # lock, and how many requests hold or await it


@asynccontextmanager
async def _one_at_a_time(email: str) -> AsyncIterator[None]:
    key = email.lower()
    lock, users = _locks.get(key, (asyncio.Lock(), 0))
    _locks[key] = (lock, users + 1)
    try:
        async with lock:
            yield
    finally:
        lock, users = _locks[key]
        if users <= 1:
            del _locks[key]  # nobody else is waiting: forget the lock
        else:
            _locks[key] = (lock, users - 1)


def _okta(request: Request) -> OktaUsersApiClient:
    client: OktaUsersApiClient = request.app.state.okta
    return client


def _user_service(request: Request) -> UserServiceClient:
    client: UserServiceClient = request.app.state.user_service
    return client


def _names(body: InvitationCreate) -> tuple[str, str]:
    local_part = str(body.email).split("@", 1)[0]
    return body.first_name or local_part, body.last_name or "Invitee"


def _read(user: UserRecord, outcome: Outcome) -> InvitationRead:
    return InvitationRead(
        uid=user.uid,
        email=user.email,
        tenant_uids=user.tenant_uids,
        status=user.status,
        created_at=user.created_at,
        outcome=outcome,
    )


def _already_active() -> HTTPException:
    """409 whose detail tells the caller to send the person to sign in, not to activate."""
    return HTTPException(
        status.HTTP_409_CONFLICT,
        {
            "code": ALREADY_ACTIVE,
            "message": "This email already has an account",
            "login": True,
        },
    )


def _okta_failed(event: str, exc: OktaError) -> HTTPException:
    # error_type tells a rate limit from an outage or a bad token; request_id is what Okta support
    # asks for. Neither holds personal data.
    log.warning(
        event,
        status_code=exc.status_code,
        code=exc.code,
        error_type=type(exc).__name__,
        request_id=exc.request_id,
    )
    return HTTPException(status.HTTP_502_BAD_GATEWAY, "Okta request failed")


def _user_service_failed(event: str, exc: UserServiceError) -> HTTPException:
    log.warning(event, status_code=exc.status_code, code=exc.code)
    return HTTPException(status.HTTP_502_BAD_GATEWAY, "User service request failed")


def _tenant_log_fields(body: InvitationCreate) -> dict[str, str]:
    # Ids and codes only (no PII).
    if body.tenant_uid is not None:
        return {"tenant_uid": str(body.tenant_uid)}
    return {"tenant_code": str(body.tenant_code)}


async def _record_okta_details(
    users: UserServiceClient, user: UserRecord, *, fatal: bool, **details: Any
) -> None:
    """Store the Okta id / status on the user. `fatal`: a failure aborts the request (502)."""
    try:
        await users.record_okta_details(user.uid, **details)
    except UserServiceError as exc:
        if fatal:
            raise _user_service_failed("okta_details_update_failed", exc) from exc
        # Okta already acted (the email is on its way): do not fail the invitation for this.
        log.warning(
            "okta_details_update_failed",
            user_uid=str(user.uid),
            status_code=exc.status_code,
            code=exc.code,
        )


async def _link_tenant(
    users: UserServiceClient, existing: UserRecord, body: InvitationCreate
) -> tuple[UserRecord, Outcome]:
    """Give an existing person the requested tenant. No Okta call and no email.

    Already a member: nothing is written. A person who is not a primary user cannot have a second
    tenant (the database refuses): that answers 409 `not_primary`. `is_primary` in the request is
    ignored for an existing person.
    """
    if body.tenant_uid is not None and body.tenant_uid in existing.tenant_uids:
        log.info(
            "user_tenant_already_linked", user_uid=str(existing.uid), **_tenant_log_fields(body)
        )
        return existing, "already_linked"
    try:
        linked = await users.add_tenant(
            existing.uid, tenant_uid=body.tenant_uid, tenant_code=body.tenant_code
        )
    except AlreadyMemberError:
        # Sent as a code, so it could not be compared above.
        log.info(
            "user_tenant_already_linked", user_uid=str(existing.uid), **_tenant_log_fields(body)
        )
        return existing, "already_linked"
    except InvalidTenantError:
        log.warning("invitation_rejected", reason="invalid_tenant", **_tenant_log_fields(body))
        raise HTTPException(422, "tenant is not an active customer tenant") from None
    except NotPrimaryError:
        log.info(
            "invitation_rejected",
            reason="not_primary_user",
            user_uid=str(existing.uid),
            **_tenant_log_fields(body),
        )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "code": "not_primary",
                "message": "Only a primary contact can belong to more than one tenant",
            },
        ) from None
    except UserServiceError as exc:
        raise _user_service_failed("user_tenant_link_failed", exc) from exc
    log.info(
        "user_tenant_linked",
        user_uid=str(existing.uid),
        tenant_uids=[str(t) for t in linked.tenant_uids],
        **_tenant_log_fields(body),
    )
    return linked, "linked"


async def _handle_existing(
    users: UserServiceClient, existing: UserRecord, body: InvitationCreate
) -> tuple[UserRecord, Outcome]:
    """What to do for an address that already has a user."""
    if existing.status not in (INVITED, ACTIVE):
        log.info("invitation_rejected", reason="account_disabled", user_uid=str(existing.uid))
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "account_disabled", "message": "This account is not active"},
        )
    # A pending person asked for the tenant they were invited to: this is a re-send (also how a
    # request that failed at Okta is retried).
    same_tenant = body.tenant_uid is not None and body.tenant_uid in existing.tenant_uids
    if existing.status == INVITED and same_tenant:
        log.info("invitation_resend_requested", user_uid=str(existing.uid))
        if "is_primary" in body.model_fields_set and body.is_primary != existing.is_primary:
            log.warning(
                "invitation_resend_changes_ignored",
                user_uid=str(existing.uid),
                fields=["is_primary"],
            )
        return existing, "created"
    return await _link_tenant(users, existing, body)


async def _record_invited(
    users: UserServiceClient, *, body: InvitationCreate, email: str, display_name: str
) -> tuple[UserRecord, Outcome]:
    """The person for this address: a new `invited` one, a pending one (re-send), or one that
    already has an account (linked to the requested tenant)."""
    try:
        existing = await users.find_external_by_email(email)
    except UserServiceError as exc:
        raise _user_service_failed("user_lookup_failed", exc) from exc
    log.info(
        "user_lookup_completed",
        found=existing is not None,
        user_status=existing.status if existing else None,
    )
    if existing is not None:
        return await _handle_existing(users, existing, body)
    try:
        created = await users.create_invited(
            email=email,
            display_name=display_name,
            tenant_uid=body.tenant_uid,
            tenant_code=body.tenant_code,
            is_primary=body.is_primary,
        )
        log.info(
            "invited_user_recorded",
            user_uid=str(created.uid),
            tenant_uids=[str(t) for t in created.tenant_uids],
            is_primary=body.is_primary,
        )
        return created, "created"
    except InvalidTenantError:
        log.warning("invitation_rejected", reason="invalid_tenant", **_tenant_log_fields(body))
        raise HTTPException(422, "tenant is not an active customer tenant") from None
    except UserExistsError:
        # Another request created it between our lookup and our create: use theirs.
        try:
            concurrent = await users.find_external_by_email(email)
        except UserServiceError as exc:
            raise _user_service_failed("user_lookup_failed", exc) from exc
        if concurrent is None:
            log.info("invitation_rejected", reason="already_has_account")
            raise _already_active() from None
        return await _handle_existing(users, concurrent, body)
    except UserServiceError as exc:
        raise _user_service_failed("user_create_failed", exc) from exc


@router.post(
    "",
    response_model=InvitationRead,
    status_code=status.HTTP_201_CREATED,
    responses={
        422: {
            "description": "Invalid email; neither or both of tenant_uid / tenant_code; or the "
            "tenant does not exist or is not a customer tenant"
        },
        200: {
            "description": "The address already has an account: the tenant was linked "
            "(`outcome` linked) or already was (`already_linked`). No invitation is sent."
        },
        409: {
            "description": "`not_primary` (a non-primary contact cannot have a second tenant), "
            "`account_disabled`, or the address is an active Okta user with no user record"
        },
        502: {"description": "Okta or the user service failed; retry the same request"},
    },
)
@trusted_service
async def create_invitation(
    body: InvitationCreate, request: Request, response: Response
) -> InvitationRead:
    okta = _okta(request)
    users = _user_service(request)
    email = str(body.email)
    first_name, last_name = _names(body)
    started = time.monotonic()

    async with _one_at_a_time(email):
        user, outcome = await _record_invited(
            users,
            body=body,
            email=email,
            display_name=f"{first_name} {last_name}".strip(),
        )
        if outcome != "created":
            # An existing person: the tenant is linked (or already was). Nothing goes to Okta.
            response.status_code = status.HTTP_200_OK
            return _read(user, outcome)
        okta_user_id, resend = await _deliver_invitation(
            okta, users, user, email=email, first_name=first_name, last_name=last_name
        )

    log.info(
        "invitation_sent",
        user_uid=str(user.uid),
        tenant_uids=[str(t) for t in user.tenant_uids],
        okta_user_id=okta_user_id,
        okta_resend=resend,
        duration_ms=round((time.monotonic() - started) * 1000, 1),
    )
    return _read(user, "created")


@router.post(
    "/resend",
    response_model=InvitationRead,
    responses={
        404: {"description": "No pending invitation for this address"},
        409: {
            "description": "Already active: detail.code is `already_active`, send the person to "
            "the sign-in page"
        },
        502: {"description": "Okta or the user service failed; retry the same request"},
    },
)
@trusted_service
async def resend_invitation(body: InvitationResend, request: Request) -> UserRecord:
    """Send a pending person a new invitation email (an expired or locked link).

    Needs only the email: the person, their tenants and their Okta user already exist.
    """
    okta = _okta(request)
    users = _user_service(request)
    email = str(body.email)
    first_name, last_name = email.split("@", 1)[0], "Invitee"
    started = time.monotonic()

    async with _one_at_a_time(email):
        try:
            user = await users.find_external_by_email(email)
        except UserServiceError as exc:
            raise _user_service_failed("user_lookup_failed", exc) from exc
        if user is None:
            log.info("invitation_resend_rejected", reason="no_invitation")
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No pending invitation")
        if user.status != INVITED:
            log.info("invitation_resend_rejected", reason="already_active", user_uid=str(user.uid))
            raise _already_active()
        okta_user_id, _ = await _deliver_invitation(
            okta, users, user, email=email, first_name=first_name, last_name=last_name
        )

    log.info(
        "invitation_resent",
        user_uid=str(user.uid),
        okta_user_id=okta_user_id,
        duration_ms=round((time.monotonic() - started) * 1000, 1),
    )
    return user


@router.post(
    "/recovery-state",
    response_model=RecoveryState,
    responses={
        404: {"description": "Okta has no user for this address"},
        502: {"description": "Okta failed; retry the same request"},
    },
)
@trusted_service
async def recovery_state(body: RecoveryStateRequest, request: Request) -> RecoveryState:
    """Okta's view of an account, for the BFF to close a password reset.

    Read only. The BFF uses `password_changed` to tell a finished reset from someone who only
    asked for one, and `status` to notice an account a reset left frozen. `sub` is the Okta user id.
    """
    okta = _okta(request)
    started = time.monotonic()
    try:
        state = await okta.get_user_state(str(body.email))
    except OktaError as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            log.info("recovery_state_checked", outcome="not_found")
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user") from exc
        raise _okta_failed("recovery_state_failed", exc) from exc
    log.info(
        "recovery_state_checked",
        outcome="found",
        okta_status=state.status,
        duration_ms=round((time.monotonic() - started) * 1000, 1),
    )
    return RecoveryState(status=state.status, password_changed=state.password_changed, sub=state.id)


async def _deliver_invitation(
    okta: OktaUsersApiClient,
    users: UserServiceClient,
    user: UserRecord,
    *,
    email: str,
    first_name: str,
    last_name: str,
) -> tuple[str, bool]:
    """Make sure the Okta user exists (STAGED) and has an invitation email on its way.

    Returns the Okta user id and whether this was a re-send of an earlier invitation.
    """
    resend = False
    okta_created_at: datetime | None = None
    try:
        okta_user_id = await okta.create_staged_user(
            email=email, first_name=first_name, last_name=last_name
        )
        okta_status = "STAGED"
        okta_created_at = datetime.now(UTC)
        log.info("okta_user_staged", user_uid=str(user.uid), okta_user_id=okta_user_id)
    except OktaUserExistsError:
        # An earlier attempt created the Okta user, or someone else owns this login.
        try:
            found = await okta.get_user(email)
        except OktaError as exc:
            raise _okta_failed("okta_lookup_failed", exc) from exc
        log.info(
            "okta_user_found",
            user_uid=str(user.uid),
            okta_user_id=found["id"],
            okta_status=found["status"],
        )
        if found["status"] == "ACTIVE":
            # The person already has a working Okta account: they sign in, not activate.
            log.info("invitation_rejected", reason="okta_user_active", user_uid=str(user.uid))
            raise _already_active() from None
        if found["status"] not in ("STAGED", "PROVISIONED"):
            log.info("invitation_rejected", reason="okta_user_in_other_state")
            raise HTTPException(
                status.HTTP_409_CONFLICT, "This email already exists in Okta"
            ) from None
        okta_user_id = found["id"]
        okta_status = found["status"]
        resend = okta_status == "PROVISIONED"
    except OktaError as exc:
        raise _okta_failed("okta_create_failed", exc) from exc

    # Keep Okta's id and status on the user before the email goes out. A failure here is
    # safe to retry (nothing has been sent yet), so it answers 502.
    await _record_okta_details(
        users,
        user,
        fatal=True,
        okta_user_id=okta_user_id,
        okta_status=okta_status,
        okta_created_at=okta_created_at,
    )

    try:
        if resend:
            await okta.resend_activation(okta_user_id)
        else:
            await okta.activate_and_send_email(okta_user_id)
    except OktaError as exc:
        # The user stays `invited`; re-POSTing retries from the Okta lookup above.
        raise _okta_failed("okta_activate_failed", exc) from exc
    log.info(
        "okta_activation_requested",
        user_uid=str(user.uid),
        okta_user_id=okta_user_id,
        action="resend" if resend else "activate",
    )
    if not resend:  # a re-send leaves the status as it was (PROVISIONED)
        await _record_okta_details(users, user, fatal=False, okta_status="PROVISIONED")
    if user.has_bounced_invitation:
        await _clear_invitation_bounce(users, user)
    return okta_user_id, resend


async def _clear_invitation_bounce(users: UserServiceClient, user: UserRecord) -> None:
    """A new email is on its way: the earlier bounce no longer describes this invitation.

    A failure is only logged: Okta has already sent the email, so the invitation must not fail.
    The case then shows the old bounce until the next send.
    """
    try:
        await users.clear_invitation_bounce(user.uid)
    except UserServiceError as exc:
        log.warning(
            "invitation_bounce_clear_failed",
            user_uid=str(user.uid),
            status_code=exc.status_code,
            code=exc.code,
        )
        return
    log.info("invitation_bounce_cleared", user_uid=str(user.uid))
