"""okta_js password recovery: the browser runs Okta's reset, the BFF opens and closes the attempt.

Okta sends the reset email and checks the emailed code and the new password; the browser talks to
Okta directly (okta-auth-js), exactly as for sign-in. The BFF does what must not happen in the
browser:

* start: staff addresses go to the staff app; a customer gets a server-side attempt (HttpOnly
  cookie, a `state` echoed back by the browser). The reset never signs the user in, so the
  next sign-in asks for the password and the emailed code (MFA).
* finish: the browser echoes the attempt's `state`, then the BFF asks the invitation service what
  Okta says about the account. Sessions end, and the screen is "password updated", only when
  the state matches AND Okta's `passwordChanged` is later than the attempt's start (less a little
  clock skew): someone who merely asked for a reset (or opened /finish for a stranger's address)
  ends nobody's sessions. Sessions are found by Okta's user id, in the in-memory store and in
  the database. A transient failure to read the account (timeout, 5xx, a malformed answer) keeps
  the attempt and answers 503, so the browser can retry; only a definitive answer closes it.
  A finished reset that leaves the account anything but ACTIVE ends the
  sessions, logs `recovery_account_state_unexpected` and shows the failed screen with a support
  reference. Only a reset that reaches /finish is checked: a browser closed before the new
  password is set never calls it, so an abandoned reset is not detected here.

Passwords, codes and tokens never reach the BFF. Email addresses are never logged.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

import httpx
from app.data import onboard_users
from app.limiter import limiter
from app.logging import get_logger
from app.signin import recovery_state_client
from app.signin.audience import is_staff_signin
from app.signin.audit import audit, email_fingerprint
from app.signin.config import EnumerationMode, SigninConfig
from app.signin.gateway import GatewayError
from app.signin.router import (
    SigninState,
    _clear_txn_cookie,
    _set_txn_cookie,
    _step,
    _txn_cookie,
    csrf,
    failed,
    get_signin_config,
    get_signin_state,
    staff_redirect_target,
)
from app.signin.transactions import SigninTransaction, Step, now
from auth_core.session_login import SessionStore
from auth_core.session_login.deps import SettingsDep, StoreDep
from authz_core import public
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from shared_api.schemas import (
    OktaRecoveryFinishRequest,
    OktaStartRequest,
    OktaStartResponse,
    SigninStep,
    SigninStepResponse,
)
from sqlalchemy.exc import SQLAlchemyError

logger = get_logger(__name__)

_STATE_KEY = "okta_state"
# Okta stamps passwordChanged on its own clock: a change a little before this attempt's start
# (by our clock) still counts, so a slow Okta clock does not turn a real reset into a failure.
_CLOCK_SKEW = timedelta(seconds=60)
_IN_FLIGHT = "recovery_finish"

router = APIRouter(prefix="/auth/recovery/okta", tags=["auth"])


@router.post(
    "/start",
    response_model=OktaStartResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("5/minute")  # type: ignore[untyped-decorator]
@public
async def start(
    request: Request,
    response: Response,
    body: OktaStartRequest,
    settings: SettingsDep,
    config: SigninConfig = Depends(get_signin_config),
) -> OktaStartResponse:
    """Begin a reset: staff go to the staff app, customers get a `state` to echo back."""
    existing: SigninState | None = getattr(request.app.state, "signin", None)
    if existing is not None:
        existing.transactions.delete(request.cookies.get(_txn_cookie(settings)))
    _clear_txn_cookie(response, settings)

    email = str(body.email).strip().lower()
    fingerprint = email_fingerprint(email)
    onboard_users.share_lookup()  # one database query for both questions below
    if await is_staff_signin(config, email):
        audit("recovery_staff_redirect", email_fp=fingerprint)
        logger.info(
            "okta_recovery_started", outcome="staff_redirect", email_fingerprint=fingerprint
        )
        return OktaStartResponse(step="staff", redirect_to=staff_redirect_target(config, email))

    signin = get_signin_state(request)
    # Explicit mode answers "not found" for anyone without an active account, so a reset is never
    # started for an invited-but-not-activated address (Okta may leave such an account frozen).
    if config.enumeration_mode is EnumerationMode.EXPLICIT:
        active = await onboard_users.has_active_account(email)
        if active is False:
            audit("recovery_requested", email_fp=fingerprint, result="unknown")
            logger.info("okta_recovery_started", outcome="not_found", email_fingerprint=fingerprint)
            return OktaStartResponse(step="not_found")
        if active is None and onboard_users.is_db_enabled():
            # With a database, None means it could not tell (an error, a timeout, or the lookup
            # cap, which an attacker can cause on purpose), so no reset is started. It is not
            # "not found" either: a real customer must not be told they have no account because
            # of an outage. A 503 lets the browser try again.
            audit("recovery_requested", email_fp=fingerprint, result="lookup_failed")
            logger.warning(
                "okta_recovery_started", outcome="lookup_failed", email_fingerprint=fingerprint
            )
            raise HTTPException(
                status_code=503, detail="The account could not be checked, try again"
            )

    state = secrets.token_urlsafe(32)
    # Longer than a sign-in attempt: the reset waits for an email and for the person to come back.
    ttl = signin.config.activation_ttl_seconds
    txn = SigninTransaction(
        email=email,
        step=Step.OKTA_IDX_RECOVERY,
        created_at=now(),
        gateway_state={_STATE_KEY: state},
        ttl_seconds=ttl,
    )
    txn_id = signin.transactions.create(txn)
    _set_txn_cookie(response, settings, txn_id, ttl)
    audit("recovery_requested", email_fp=fingerprint)
    logger.info("okta_recovery_started", outcome="idx", email_fingerprint=fingerprint)
    return OktaStartResponse(step="idx", state=state)


@router.post(
    "/finish",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
@public
async def finish(
    request: Request,
    response: Response,
    body: OktaRecoveryFinishRequest,
    settings: SettingsDep,
    store: StoreDep,
    signin: SigninState = Depends(get_signin_state),
    config: SigninConfig = Depends(get_signin_config),
) -> SigninStepResponse:
    """Close the reset: end the user's sessions if Okta shows the password really changed."""
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.OKTA_IDX_RECOVERY:
        return failed(
            response,
            settings,
            signin,
            txn_id,
            ValueError("no recovery attempt"),
            "recovery_no_attempt",
        )
    fingerprint = email_fingerprint(txn.email)

    expected = str(txn.gateway_state.get(_STATE_KEY, ""))
    if not expected or not secrets.compare_digest(expected.encode(), body.state.encode()):
        # Not the state /start returned for this attempt: end it, and end nobody's sessions.
        audit("recovery_password_reset", email_fp=fingerprint, result="state_mismatch")
        logger.warning("recovery_finish_rejected", reason="state_mismatch")
        return failed(
            response,
            settings,
            signin,
            txn_id,
            ValueError("state mismatch"),
            "recovery_state_mismatch",
        )

    if _IN_FLIGHT in txn.in_flight:
        # A second call (a retry, another tab) while the first is reading the account.
        logger.warning("signin_duplicate_request_refused", handler=_IN_FLIGHT)
        raise HTTPException(status_code=409, detail="The reset is already being closed")
    txn.in_flight.add(_IN_FLIGHT)
    try:
        account = await recovery_state_client.get_recovery_state(config, txn.email)
    except (GatewayError, httpx.HTTPError) as e:
        # Not a definitive answer: keep the attempt so the browser can ask again. The user may
        # really have reset the password; closing the attempt now would lose that.
        logger.warning("recovery_finish_deferred", error_type=type(e).__name__)
        raise HTTPException(
            status_code=503, detail="The account state could not be read, try again"
        ) from e
    finally:
        txn.in_flight.discard(_IN_FLIGHT)

    # A definitive answer: this attempt closes once, whatever the outcome.
    signin.transactions.delete(txn_id)
    _clear_txn_cookie(response, settings)

    started = datetime.fromtimestamp(txn.created_at, UTC) - _CLOCK_SKEW
    if account is None or account.password_changed is None or account.password_changed <= started:
        audit("recovery_password_reset", email_fp=fingerprint, result="not_changed")
        logger.warning("recovery_finish_rejected", reason="password_not_changed")
        return failed(
            response,
            settings,
            signin,
            None,
            ValueError("password not changed"),
            "recovery_unchanged",
        )

    # The password did change, so the user's sessions end whatever state the account is in.
    ended, end_failed = await _end_sessions(store, account.sub)
    audit(
        "recovery_password_reset",
        email_fp=fingerprint,
        sessions_ended=ended,
        sessions_end_failed=end_failed or None,
    )
    if account.status != "ACTIVE":
        # Locked out or otherwise unusable: do not say "Password updated" and send them to a
        # sign-in that will refuse them. The 3.14 screen carries a support reference.
        logger.warning(
            "recovery_account_state_unexpected",
            okta_status=account.status,
            email_fingerprint=fingerprint,
            sessions_ended=ended,
        )
        return failed(
            response,
            settings,
            signin,
            None,
            ValueError("account not active after reset"),
            "recovery_account_state",
        )
    logger.info("okta_recovery_finished", outcome="reset", sessions_ended=ended)
    return _step(SigninStep.PASSWORD_UPDATED)


async def _end_sessions(store: SessionStore, okta_user_id: str) -> tuple[int, bool]:
    """End every session of the Okta user, wherever it is kept. Returns (ended, store_failed).

    Sessions are matched on Okta's user id, not the token `sub` (which can be the login name).
    A database failure is logged and audited, not hidden, but does not turn a real password
    change into a failure screen: the next sign-in ends every other session (ADR-0006) anyway.
    """
    ended = store.delete_for_idp_user_id(okta_user_id) + store.delete_for_sub(okta_user_id)
    try:
        ended += await onboard_users.end_sessions_for_okta_user(okta_user_id)
    except SQLAlchemyError as e:
        logger.error("recovery_sessions_end_failed", error_type=type(e).__name__)
        return ended, True
    return ended, False


def build_okta_js_recovery_router() -> APIRouter:
    return router
