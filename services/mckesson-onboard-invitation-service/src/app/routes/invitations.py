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

A user the onboarding recorded as `pending_approval` (the contact of a customer, made when the
onboarding starts) IS invited: the first invitation. They are given the requested tenant if they
lack it, moved to `invited` through the user-service (`POST /users/{uid}/invite`), then Okta
creates them and sends the email, as for a new address (action `invited`, header
`X-Address-Had-Account: false`: they have no account yet). To send that contact another email
later (expired link, bounce), use `POST /invitationService/resend`.

Any other address that already has a user is not invited again and gets no email. It is given the
tenant asked for (`POST /users/{uid}/tenants` on the user-service; a tenant code no tenant has yet
creates the customer tenant), whether the user is pending (`invited`) or active. Asking for a
tenant the user already has is 409 `already_member`. A disabled user is left alone.

The answer for a new or an existing address is 202 `{"status": "accepted"}`: it carries no uid,
email, status or tenant. The calling service alone is told whether the address already had an
account, in the `X-Address-Had-Account` header (`true`/`false`); it must not pass that on. What
happened is logged (`action`: created, invited, linked, ignored).

The user row turns `active` later, on the person's first sign-in to the customer app
(bff-customer, GET /me).

This service never touches the database; `onboard.user` belongs to the user-service. Recording the
person first means a bad tenant is rejected (422) before anything is sent to Okta. Names Okta would
refuse (over 50 characters, markup, digits) are refused (422) before step 1 (MPL344-D2).

An Okta failure answers a status and a `detail` of `{code, message, retryable, reference}`
(`reference` is this request's id, also the `x-request-id` header): 422
`okta_validation_failed` (Okta refused the profile; `detail.causes`), 503 `okta_rate_limited`
(retryable), 502 `okta_unavailable` (retryable), 502 `okta_misconfigured` (this service's
credentials or scopes), 503 `okta_user_limit_reached` (the org's licensed active users) or 502
`okta_request_failed` (anything else). The user stays `invited`; when `retryable`, sending the
same request again resumes: it finds the `invited` user that has no Okta status yet, or the
Okta user the failed attempt created (STAGED: activate it; PROVISIONED: re-send the email). An
address that already has an account is given the tenant (see above) or answers 409.

Repeats: both calls take an optional `Idempotency-Key` header (the workflow runner sends its outbox
row's key). Once a key has sent the email, the same key for the same address sends nothing more and
answers as the first call did (202 `accepted` with `X-Address-Had-Account: false`, or the user for a
resend): so a caller that lost the answer, or failed while saving it, can repeat the request without
the person getting a second email, and a repeat of the first invitation as a resend is covered too.
A failed attempt is not remembered, so repeating it runs again. The same key for another address is
422 `idempotency_key_reused`. The memory is in this process (see `app/idempotency.py`).

Auth: a trusted internal caller only (`@trusted_service`): the shared interceptor needs
`X-API-Key` to equal INTERNAL_API_KEY; with no key configured every call is refused, except when
ENVIRONMENT is `local` (see app/authz.py).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import structlog
from authz_core import trusted_service
from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from mckesson_logging import get_logger
from okta_client import (
    OktaAuthError,
    OktaError,
    OktaOutcomeUnknownError,
    OktaRateLimitError,
    OktaUnavailableError,
    OktaUserExistsError,
    OktaUsersApiClient,
    OktaValidationError,
)

from app.idempotency import MAX_KEY_LENGTH, KeyReused, SentInvitations, short
from app.schemas.invitation import (
    FactorResetRequest,
    InvitationCreate,
    InvitationRead,
    InvitationResend,
    InvitationResult,
    RecoveryState,
    RecoveryStateRequest,
)
from app.user_service import (
    AlreadyMemberError,
    InvalidTenantError,
    UserExistsError,
    UserRecord,
    UserServiceClient,
    UserServiceError,
)

log = get_logger(__name__)

INVITED = "invited"
ACTIVE = "active"
# What the onboarding makes its contact: recorded, not yet invited (`UserStatus.PENDING_APPROVAL`).
PENDING_APPROVAL = "pending_approval"
# Okta's names for a person invited without them (both are required in Okta's profile).
DEFAULT_FIRST_NAME = "Test"
DEFAULT_LAST_NAME = "User"
ALREADY_ACTIVE = "already_active"

# What a call did for the address (logged; the body is the same for all of them).
Action = Literal["created", "invited", "linked", "ignored"]
# Told to the calling service only (never in the body): did this address already have an account?
# The caller must not pass it on to the person who asked.
HAD_ACCOUNT_HEADER = "x-address-had-account"
DELIVERS = ("created", "invited")  # the actions that send the person an Okta email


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


# The caller's key for a request that may be repeated (see "Repeats" above).
IdempotencyKey = Annotated[
    str | None, Header(alias="Idempotency-Key", min_length=1, max_length=MAX_KEY_LENGTH)
]


def _sent(request: Request) -> SentInvitations:
    store: SentInvitations = request.app.state.sent_invitations
    return store


def _already_sent(request: Request, key: str | None, email: str, call: str) -> bool:
    """Did this key already send the email to this address? (Logged; never the address.)"""
    if not key:
        return False
    try:
        if not _sent(request).was_sent(key, email):
            return False
    except KeyReused:
        log.warning("idempotency_key_reused", call=call, key=short(key))
        raise HTTPException(
            422,
            detail={
                "code": "idempotency_key_reused",
                "message": "This Idempotency-Key already sent an invitation to another address",
                "retryable": False,
            },
        ) from None
    log.info("invitation_replayed", call=call, key=short(key))
    return True


def _names(body: InvitationCreate) -> tuple[str, str]:
    # Okta requires both names; a name the request leaves out is a placeholder for now.
    return body.first_name or DEFAULT_FIRST_NAME, body.last_name or DEFAULT_LAST_NAME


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


# What the caller gets when Okta fails: a status and a code per kind of failure, whether sending
# the same request again can help, and the reference (this request's id) to quote to support.
# Okta's own status is never passed through: its 401/403 are about this service's credentials or
# the Okta org, not about the caller. Okta's text stays in the logs.
@dataclass(frozen=True)
class _OktaFailure:
    status: int
    code: str
    message: str
    retryable: bool


OKTA_VALIDATION_FAILED = _OktaFailure(
    422, "okta_validation_failed", "Okta refused the user's profile", False
)
OKTA_RATE_LIMITED = _OktaFailure(
    503, "okta_rate_limited", "Okta is limiting requests; try again in a minute", True
)
OKTA_UNAVAILABLE = _OktaFailure(
    502, "okta_unavailable", "Okta could not be reached; try again", True
)
# A call that must not be repeated (an activation email, a factor reset) got a 5xx or no reply:
# Okta may have acted already, and a second try could send another email and void the first link.
OKTA_OUTCOME_UNKNOWN = _OktaFailure(
    502,
    "okta_outcome_unknown",
    "Okta did not confirm the request; check its result (for an invitation, whether the person "
    "received the email) before trying again",
    False,
)
OKTA_MISCONFIGURED = _OktaFailure(
    502, "okta_misconfigured", "Okta refused this service's credentials", False
)
OKTA_USER_LIMIT_REACHED = _OktaFailure(
    503, "okta_user_limit_reached", "The Okta org has reached its limit of active users", False
)
OKTA_REQUEST_FAILED = _OktaFailure(502, "okta_request_failed", "Okta request failed", False)

# Okta's errorCode when activating a user would pass the org's licensed number of active users.
_OKTA_USER_LIMIT_CODE = "user_activation_failure_due_to_limit"


def _classify(exc: OktaError) -> _OktaFailure:
    if isinstance(exc, OktaValidationError):
        # The input is wrong, not Okta: the caller corrects it (Okta's causes name the field).
        return OKTA_VALIDATION_FAILED
    if isinstance(exc, OktaRateLimitError):
        return OKTA_RATE_LIMITED
    if isinstance(exc, OktaOutcomeUnknownError):
        return OKTA_OUTCOME_UNKNOWN
    if isinstance(exc, OktaUnavailableError):
        return OKTA_UNAVAILABLE
    if exc.code == _OKTA_USER_LIMIT_CODE:
        return OKTA_USER_LIMIT_REACHED
    if isinstance(exc, OktaAuthError) or exc.status_code == status.HTTP_403_FORBIDDEN:
        # A bad or expired credential, or a service app without the scope or admin role.
        return OKTA_MISCONFIGURED
    return OKTA_REQUEST_FAILED


# Failures that need someone's attention (ADR-0005): Okta is down or limiting us (after the
# retries), our credentials are refused, or the org is out of licences. The rest (a profile Okta
# refuses, an unknown user, any other client error) is the caller's: WARNING.
_NEEDS_ATTENTION = frozenset(
    {
        OKTA_RATE_LIMITED.code,
        OKTA_UNAVAILABLE.code,
        OKTA_OUTCOME_UNKNOWN.code,
        OKTA_MISCONFIGURED.code,
        OKTA_USER_LIMIT_REACHED.code,
    }
)


def _okta_failed(event: str, exc: OktaError) -> HTTPException:
    failure = _classify(exc)
    # error_type tells a rate limit from an outage or a bad token; okta_request_id is what Okta
    # support asks for. None of them holds personal data. Okta's id has its own field: `request_id`
    # is the correlation ID the middleware binds, and must not be replaced on this line.
    fields: dict[str, Any] = {
        "status_code": exc.status_code,
        "code": exc.code,
        "error_type": type(exc).__name__,
        "okta_request_id": exc.request_id,
        "outcome": failure.code,
    }
    if failure.code in _NEEDS_ATTENTION:
        log.error(event, exc_info=exc, **fields)
    else:
        log.warning(event, **fields)
    detail: dict[str, Any] = {
        "code": failure.code,
        "message": failure.message,
        "retryable": failure.retryable,
        "reference": structlog.contextvars.get_contextvars().get("request_id"),
    }
    if isinstance(exc, OktaValidationError):
        detail["causes"] = exc.causes
    return HTTPException(failure.status, detail)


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


async def _invite_pending(
    users: UserServiceClient, existing: UserRecord, body: InvitationCreate
) -> tuple[UserRecord, Action]:
    """The first invitation of a contact the onboarding recorded as `pending_approval`.

    Makes sure they have the requested tenant (they usually do: the onboarding put them in it, so
    `already_member` is expected here, not an error), then moves them to `invited`. The caller
    then has Okta create them and send the email. Done before anything goes to Okta, as for a new
    address: a refused tenant stops it with nothing sent. After this the person is `invited`, so
    a retry of the same request is `POST /invitationService/resend`.
    """
    try:
        await users.add_tenant(
            existing.uid, tenant_uid=body.tenant_uid, tenant_code=body.tenant_code
        )
    except AlreadyMemberError:
        pass  # the onboarding already made them a member of this tenant
    except InvalidTenantError:
        log.warning("invitation_rejected", reason="invalid_tenant", **_tenant_log_fields(body))
        raise HTTPException(422, "tenant is not an active customer tenant") from None
    except UserServiceError as exc:
        raise _user_service_failed("tenant_link_failed", exc) from exc
    try:
        invited = await users.mark_invited(existing.uid)
    except UserServiceError as exc:
        if exc.code == "not_pending_approval":
            # Someone changed the person between our lookup and now (they signed up, or were
            # disabled): do not email them.
            log.info("invitation_rejected", reason="no_longer_pending", user_uid=str(existing.uid))
            raise _already_active() from None
        raise _user_service_failed("user_invite_failed", exc) from exc
    log.info(
        "pending_user_invited",
        user_uid=str(invited.uid),
        tenant_uids=[str(t) for t in invited.tenant_uids],
    )
    return invited, "invited"


def _never_reached_okta(existing: UserRecord) -> bool:
    """An `invited` person whose invitation never got to Okta (no Okta status is recorded).

    The record is made `invited` before Okta is called, so a failed first send leaves exactly
    this: nobody has been emailed, and a repeat of the request must deliver, not answer 409.
    """
    return (
        existing.status == INVITED
        and existing.addon_info is not None
        and existing.addon_info.okta_status is None
    )


async def _resume_undelivered(
    users: UserServiceClient, existing: UserRecord, body: InvitationCreate
) -> tuple[UserRecord, Action]:
    """Finish an invitation an Okta failure left undelivered: the tenant, then the email."""
    try:
        await users.add_tenant(
            existing.uid, tenant_uid=body.tenant_uid, tenant_code=body.tenant_code
        )
    except AlreadyMemberError:
        pass  # the failed attempt already linked them
    except InvalidTenantError:
        log.warning("invitation_rejected", reason="invalid_tenant", **_tenant_log_fields(body))
        raise HTTPException(422, "tenant is not an active customer tenant") from None
    except UserServiceError as exc:
        raise _user_service_failed("tenant_link_failed", exc) from exc
    log.info("invitation_resumed", user_uid=str(existing.uid))
    return existing, "invited"


async def _handle_existing(
    users: UserServiceClient, existing: UserRecord, body: InvitationCreate
) -> tuple[UserRecord, Action]:
    """What to do for an address that already has a user: give them the tenant asked for.

    No email goes out, whether the user is pending or active. Asking for a tenant they already
    have is a 409; a disabled user is left alone.
    """
    if existing.status == PENDING_APPROVAL:
        return await _invite_pending(users, existing, body)
    if existing.status not in (INVITED, ACTIVE):
        log.info("invitation_ignored", reason="account_disabled", user_uid=str(existing.uid))
        return existing, "ignored"
    if _never_reached_okta(existing):
        return await _resume_undelivered(users, existing, body)
    try:
        linked = await users.add_tenant(
            existing.uid, tenant_uid=body.tenant_uid, tenant_code=body.tenant_code
        )
    except AlreadyMemberError:
        log.info(
            "invitation_rejected",
            reason="already_member",
            user_uid=str(existing.uid),
            **_tenant_log_fields(body),
        )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "already_member", "message": "This email already belongs to that tenant"},
        ) from None
    except InvalidTenantError:
        log.warning("invitation_rejected", reason="invalid_tenant", **_tenant_log_fields(body))
        raise HTTPException(422, "tenant is not an active customer tenant") from None
    except UserServiceError as exc:
        raise _user_service_failed("tenant_link_failed", exc) from exc
    log.info(
        "existing_user_linked",
        user_uid=str(existing.uid),
        user_status=existing.status,
        tenant_uids=[str(t) for t in linked.tenant_uids],
        **_tenant_log_fields(body),
    )
    return linked, "linked"


async def _record_invited(
    users: UserServiceClient, *, body: InvitationCreate, email: str, display_name: str
) -> tuple[UserRecord, Action]:
    """The person for this address: a new `invited` one, a pending one (re-send), or one that
    already has an account (given the requested tenant)."""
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
            # The user-service said the address exists, then could not find it: not an account the
            # person should be sent to sign in to. Say so and let the caller retry.
            log.warning("invitation_race_unresolved")
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, "User service is not consistent yet; retry"
            ) from None
        return await _handle_existing(users, concurrent, body)
    except UserServiceError as exc:
        raise _user_service_failed("user_create_failed", exc) from exc


@router.post(
    "",
    response_model=InvitationResult,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        422: {
            "description": "Invalid email; a first or last name over 50 characters or with "
            "characters other than letters and ' - . , and spaces; neither or both of "
            "tenant_uid / tenant_code; the tenant does not exist or is not a customer tenant; "
            "or Okta refused the profile (detail.code `okta_validation_failed`, detail.causes)"
        },
        409: {
            "description": "The address already belongs to that tenant (`already_member`), "
            "is already signed up, or already exists in Okta"
        },
        502: {
            "description": "Okta failed (detail.code okta_unavailable, okta_misconfigured or "
            "okta_request_failed; detail.retryable says whether to send it again) or the user "
            "service failed (retry)"
        },
        503: {
            "description": "Okta is rate limiting (okta_rate_limited, retry later) or the Okta "
            "org is at its active-user limit (okta_user_limit_reached, not retryable)"
        },
    },
)
@trusted_service
async def create_invitation(
    body: InvitationCreate,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey = None,
) -> InvitationResult:
    """Invite a person to a customer tenant.

    202 `accepted` for a new address (invitation email sent) and for one that already has an account
    (given the tenant, no email); 409 `already_member` when it already has that tenant. The calling
    service learns which from the `X-Address-Had-Account` header (`true` or `false`) and must not
    pass it on. What really happened is in the log (`action`).
    """
    okta = _okta(request)
    users = _user_service(request)
    email = str(body.email)
    first_name, last_name = _names(body)
    started = time.monotonic()

    async with _one_at_a_time(email):
        if _already_sent(request, idempotency_key, email, "invite"):
            # the same request already sent the email: say what the first answer said, send nothing
            response.headers[HAD_ACCOUNT_HEADER] = "false"
            return InvitationResult()
        user, action = await _record_invited(
            users,
            body=body,
            email=email,
            display_name=f"{first_name} {last_name}".strip(),
        )
        if action not in DELIVERS:
            # An existing person: given the tenant. Nothing goes to Okta.
            log.info(
                "invitation_not_sent",
                action=action,
                duration_ms=round((time.monotonic() - started) * 1000, 1),
            )
            response.headers[HAD_ACCOUNT_HEADER] = "true"
            return InvitationResult()
        okta_user_id, resend = await _deliver_invitation(
            okta, users, user, email=email, first_name=first_name, last_name=last_name
        )
        if idempotency_key:
            _sent(request).record(idempotency_key, email)

    log.info(
        "invitation_sent",
        action=action,
        user_uid=str(user.uid),
        tenant_uids=[str(t) for t in user.tenant_uids],
        okta_user_id=okta_user_id,
        okta_resend=resend,
        duration_ms=round((time.monotonic() - started) * 1000, 1),
    )
    response.headers[HAD_ACCOUNT_HEADER] = "false"
    return InvitationResult()


@router.post(
    "/resend",
    response_model=InvitationRead,
    responses={
        404: {"description": "No pending invitation for this address"},
        409: {
            "description": "Already active: detail.code is `already_active`, send the person to "
            "the sign-in page"
        },
        502: {
            "description": "Okta failed (detail.code okta_unavailable, okta_misconfigured or "
            "okta_request_failed; detail.retryable says whether to send it again) or the user "
            "service failed (retry)"
        },
        503: {
            "description": "Okta is rate limiting (okta_rate_limited, retry later) or the Okta "
            "org is at its active-user limit (okta_user_limit_reached, not retryable)"
        },
    },
)
@trusted_service
async def resend_invitation(
    body: InvitationResend, request: Request, idempotency_key: IdempotencyKey = None
) -> UserRecord:
    """Send a pending person a new invitation email (an expired or locked link).

    Needs only the email: the person, their tenants and their Okta user already exist. The name
    (optional) is used only if the Okta user has to be made again.
    """
    okta = _okta(request)
    users = _user_service(request)
    email = str(body.email)
    first_name = body.first_name or DEFAULT_FIRST_NAME
    last_name = body.last_name or DEFAULT_LAST_NAME
    started = time.monotonic()

    async with _one_at_a_time(email):
        try:
            user = await users.find_external_by_email(email)
        except UserServiceError as exc:
            raise _user_service_failed("user_lookup_failed", exc) from exc
        if user is None:
            log.info("invitation_resend_rejected", reason="no_invitation")
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No pending invitation")
        if _already_sent(request, idempotency_key, email, "resend"):
            return user  # the same request already sent the email (even if they signed in since)
        if user.status != INVITED:
            log.info("invitation_resend_rejected", reason="already_active", user_uid=str(user.uid))
            raise _already_active()
        okta_user_id, _ = await _deliver_invitation(
            okta, users, user, email=email, first_name=first_name, last_name=last_name
        )
        if idempotency_key:
            _sent(request).record(idempotency_key, email)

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
        404: {"description": "Okta has no user for this address or id"},
        502: {
            "description": "Okta failed: detail.code okta_unavailable (retry), "
            "okta_misconfigured or okta_request_failed"
        },
        503: {"description": "Okta is rate limiting: detail.code okta_rate_limited (retry later)"},
    },
)
@trusted_service
async def recovery_state(body: RecoveryStateRequest, request: Request) -> RecoveryState:
    """Okta's view of an account, by email or by Okta user id. Read only.

    The BFF uses it to close a password reset (`password_changed` tells a finished reset from
    someone who only asked for one; `status` notices an account a reset left frozen), and its
    Okta event hook reads the real status after an activation or a password change (MPL344-D1).
    `sub` is the Okta user id.
    """
    okta = _okta(request)
    started = time.monotonic()
    try:
        state = await okta.get_user_state(body.login)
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


@router.post(
    "/reset-factors",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"description": "Okta has no user with this id"},
        502: {
            "description": "Okta failed: detail.code okta_unavailable (retry), "
            "okta_misconfigured or okta_request_failed"
        },
        503: {"description": "Okta is rate limiting: detail.code okta_rate_limited (retry later)"},
    },
)
@trusted_service
async def reset_factors(body: FactorResetRequest, request: Request) -> None:
    """Remove every factor (passkey, email, ...) enrolled for this Okta account (MPL344-D1).

    bff-customer's Okta event hook calls it when a customer is deactivated: Okta removes the
    password then but keeps the factors, so a reactivated person would get their old passkey back.
    After the reset they set everything up again through the normal activation. Safe to repeat.
    """
    okta = _okta(request)
    started = time.monotonic()
    try:
        await okta.reset_factors(body.okta_user_id)
    except OktaError as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            log.info("okta_factors_reset", okta_user_id=body.okta_user_id, outcome="not_found")
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user") from exc
        raise _okta_failed("okta_factor_reset_failed", exc) from exc
    log.info(
        "okta_factors_reset",
        okta_user_id=body.okta_user_id,
        outcome="reset",
        duration_ms=round((time.monotonic() - started) * 1000, 1),
    )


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
