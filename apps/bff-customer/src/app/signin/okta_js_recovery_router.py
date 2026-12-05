"""okta_js password recovery: the browser runs Okta's reset, the BFF opens and closes the attempt.

Okta sends the reset email and checks the emailed code and the new password; the browser talks to
Okta directly (okta-auth-js), exactly as for sign-in. The BFF does what must not happen in the
browser:

* start: staff addresses go to the staff app; a customer gets a server-side attempt (HttpOnly
  cookie, a `state` echoed back by the browser). The reset never signs the user in, so the
  next sign-in asks for the password and the emailed code (MFA).
* finish: ask the invitation service what Okta says about the account. Sessions end, and the
  screen is "password updated", only when Okta's `passwordChanged` is later than the attempt's
  start: someone who merely asked for a reset (or opened /finish for a stranger's address) ends
  nobody's sessions. A finished reset that leaves the account anything but ACTIVE ends the
  sessions, logs `recovery_account_state_unexpected` and shows the failed screen with a support
  reference. Only a reset that reaches /finish is checked: a browser closed before the new
  password is set never calls it, so an abandoned reset is not detected here.

Passwords, codes and tokens never reach the BFF. Email addresses are never logged.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime

import httpx
from app.data import onboard_users
from app.limiter import limiter
from app.logging import get_logger
from app.signin import recovery_state_client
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
from auth_core.session_login.deps import SettingsDep, StoreDep
from authz_core import public
from fastapi import APIRouter, Depends, Request, Response
from shared_api.schemas import (
    OktaStartRequest,
    OktaStartResponse,
    SigninStep,
    SigninStepResponse,
)

logger = get_logger(__name__)

_STATE_KEY = "okta_state"

router = APIRouter(prefix="/auth/recovery/okta", tags=["auth"])


@router.post(
    "/start",
    response_model=OktaStartResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@public
@limiter.limit("5/minute")  # type: ignore[untyped-decorator]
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
    if config.is_staff_email(email):
        audit("recovery_staff_redirect", email_fp=fingerprint)
        logger.info(
            "okta_recovery_started", outcome="staff_redirect", email_fingerprint=fingerprint
        )
        return OktaStartResponse(step="staff", redirect_to=staff_redirect_target(config, email))

    signin = get_signin_state(request)
    # Explicit mode answers "not found" for anyone without an active account, so a reset is never
    # started for an invited-but-not-activated address (Okta may leave such an account frozen).
    if config.enumeration_mode is EnumerationMode.EXPLICIT:
        if await onboard_users.has_active_account(email) is False:
            audit("recovery_requested", email_fp=fingerprint, result="unknown")
            logger.info("okta_recovery_started", outcome="not_found", email_fingerprint=fingerprint)
            return OktaStartResponse(step="not_found")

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
@public
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def finish(
    request: Request,
    response: Response,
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
    # One attempt closes once, whatever the outcome.
    signin.transactions.delete(txn_id)
    _clear_txn_cookie(response, settings)
    fingerprint = email_fingerprint(txn.email)

    try:
        account = await recovery_state_client.get_recovery_state(config, txn.email)
    except (GatewayError, httpx.HTTPError) as e:
        return failed(response, settings, signin, None, e, "recovery_state")

    started = datetime.fromtimestamp(txn.created_at, UTC)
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
    ended = store.delete_for_sub(account.sub)
    audit("recovery_password_reset", email_fp=fingerprint, sessions_ended=ended)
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


def build_okta_js_recovery_router() -> APIRouter:
    return router
