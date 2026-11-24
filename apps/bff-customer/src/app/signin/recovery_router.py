"""Password recovery API (screens 3.6 to 3.10).

  3.6 email -> 3.7 "Check your email" (always the same answer, so it never
  reveals whether an account exists) -> reset link (3.15) -> 3.8 new
  password (3.9 if the link expired or was used) -> 3.10 "Password updated".

The reset token arrives in the request body, is exchanged once for a
server-side attempt (cookie), and is never logged. A reset also unlocks
the account (3.5 "Reset your password").
"""

from __future__ import annotations

from app.limiter import limiter
from app.signin.audit import audit, email_fingerprint
from app.signin.gateway import RecoveryTokenStatus
from app.signin.router import (
    _PROVIDER_ERRORS,
    SigninState,
    _clear_txn_cookie,
    _current_step,
    _set_txn_cookie,
    _step,
    _txn_cookie,
    csrf,
    dev_link_value,
    failed,
    get_signin_state,
)
from app.signin.transactions import SigninTransaction, Step, now
from auth_core.session_login.deps import SettingsDep, StoreDep
from fastapi import APIRouter, Depends, Request, Response
from shared_api.schemas import (
    NewPasswordRequest,
    RecoveryStartRequest,
    RecoveryTokenRequest,
    SigninError,
    SigninStep,
    SigninStepResponse,
)

# Module level: slowapi registers a limit each time a handler is decorated.
router = APIRouter(prefix="/auth/recovery", tags=["auth"])


@router.post(
    "/start",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("5/minute")  # type: ignore[untyped-decorator]
async def start(
    request: Request,
    response: Response,
    body: RecoveryStartRequest,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """3.6 / 3.9 "Send reset link": always 3.7."""
    signin.transactions.delete(request.cookies.get(_txn_cookie(settings)))
    email = str(body.email).strip().lower()
    link = None
    if signin.may_email(email):
        try:
            link = await signin.gateway.start_recovery(email)
        except _PROVIDER_ERRORS as e:
            return failed(response, settings, signin, None, e, "recovery_start")
    audit("recovery_requested", email_fp=email_fingerprint(email))
    # Keep the email server-side so 3.7 "Resend" works without retyping.
    txn = SigninTransaction(email=email, step=Step.RESET_SENT, created_at=now(), code_sent_at=now())
    txn_id = signin.transactions.create(txn)
    _set_txn_cookie(response, settings, txn_id, signin.config.transaction_ttl_seconds)
    return _step(SigninStep.RESET_SENT, txn, dev_link=dev_link_value(link, signin))


@router.post(
    "/resend",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("3/minute")  # type: ignore[untyped-decorator]
async def resend(
    request: Request,
    response: Response,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """3.7 "Resend"."""
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.RESET_SENT:
        return _current_step(txn)
    wait = signin.config.resend_cooldown_seconds - int(now() - txn.code_sent_at)
    if wait > 0:
        return _step(
            SigninStep.RESET_SENT, txn, error=SigninError.RESEND_TOO_SOON, retry_after_seconds=wait
        )
    try:
        link = await signin.gateway.start_recovery(txn.email)
    except _PROVIDER_ERRORS as e:
        return failed(response, settings, signin, txn_id, e, "recovery_resend")
    txn.code_sent_at = now()
    audit("recovery_resent", email_fp=email_fingerprint(txn.email))
    return _step(SigninStep.RESET_SENT, txn, dev_link=dev_link_value(link, signin))


@router.post(
    "/token",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def open_link(
    request: Request,
    response: Response,
    body: RecoveryTokenRequest,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """Open the reset link: 3.8, or 3.9 if it expired or was already used."""
    signin.transactions.delete(request.cookies.get(_txn_cookie(settings)))
    _clear_txn_cookie(response, settings)
    try:
        check = await signin.gateway.check_recovery_token(body.token)
    except _PROVIDER_ERRORS as e:
        return failed(response, settings, signin, None, e, "recovery_token")
    if check.status is not RecoveryTokenStatus.VALID:
        audit("recovery_link", result="expired")
        return _step(SigninStep.RESET_EXPIRED)
    txn = SigninTransaction(
        email=check.email, step=Step.SET_NEW_PASSWORD, created_at=now(), gateway_state=check.state
    )
    txn_id = signin.transactions.create(txn)
    _set_txn_cookie(response, settings, txn_id, signin.config.transaction_ttl_seconds)
    audit("recovery_link", result="valid", email_fp=email_fingerprint(check.email))
    return _current_step(txn)


@router.post(
    "/password",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def set_password(
    request: Request,
    response: Response,
    body: NewPasswordRequest,
    settings: SettingsDep,
    store: StoreDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """3.8: the new password. 3.10 on success; the user then signs in again."""
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.SET_NEW_PASSWORD:
        return _current_step(txn)
    try:
        result = await signin.gateway.reset_password(txn.gateway_state, body.password)
    except _PROVIDER_ERRORS as e:
        return failed(response, settings, signin, txn_id, e, "recovery_password")
    fingerprint = email_fingerprint(txn.email)
    if not result.ok and result.expired:
        signin.transactions.delete(txn_id)
        _clear_txn_cookie(response, settings)
        return _step(SigninStep.RESET_EXPIRED)
    if not result.ok:
        return _step(
            SigninStep.SET_NEW_PASSWORD,
            txn,
            error=SigninError.PASSWORD_POLICY,
            failed_rules=result.failed_rules,
        )
    ended = store.delete_for_sub(result.sub) if result.sub else 0
    audit("recovery_password_reset", email_fp=fingerprint, sessions_ended=ended)
    signin.transactions.delete(txn_id)
    _clear_txn_cookie(response, settings)
    return _step(SigninStep.PASSWORD_UPDATED)


def build_recovery_router() -> APIRouter:
    return router
