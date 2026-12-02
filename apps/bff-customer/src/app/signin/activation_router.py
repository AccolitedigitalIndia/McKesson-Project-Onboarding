"""Invitation and activation API (screens 2.4 to 2.11, 2.2b, 2.5).

Order, enforced server-side like sign-in:
  invitation link -> Log In screen for the invited email (Continue)
  -> choose a sign-in method (2.6)
     -> passkey (2.7)  -> emailed code (2.9) -> account ready (2.11)
     -> password (2.8) -> emailed code (2.9) -> account ready (2.11)

There is one emailed code, after the sign-in is created. It proves the person
holding the link owns the invited inbox: until it checks out, the new passkey
or password is held, not saved, so a forwarded link cannot leave a sign-in on
the account. Three wrong codes disable the link (2.4). For the password path
the code also sets up the email second step used at every sign-in. Activation
ends signed in (the identity provider returns tokens at the end), so 2.11
leads straight into onboarding.

Same rules as the sign-in API: same-origin POSTs, per-client rate limits,
audit events, no passwords/codes/tokens in logs or responses. The
invitation token arrives in the request body, never in a logged URL.
"""

from __future__ import annotations

from typing import Literal

from app.limiter import limiter
from app.signin.audit import audit, email_fingerprint
from app.signin.gateway import ActivationStatus, OtpResult, OtpStatus
from app.signin.invitation_client import request_new_invitation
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
    finish_signin,
    get_signin_state,
)
from app.signin.transactions import SigninTransaction, Step, now
from auth_core.session_login.deps import SettingsDep, StoreDep
from fastapi import APIRouter, Depends, Request, Response
from shared_api.schemas import (
    ActivationBackRequest,
    ActivationMethodRequest,
    ActivationStartRequest,
    NewPasswordRequest,
    RecoveryStartRequest,
    SigninCodeRequest,
    SigninError,
    SigninPasskeyRequest,
    SigninStep,
    SigninStepResponse,
)

# Module level: slowapi registers a limit each time a handler is decorated.
router = APIRouter(prefix="/auth/activation", tags=["auth"])


def _txn(
    request: Request, signin: SigninState, settings: object
) -> tuple[str | None, SigninTransaction | None]:
    txn_id = request.cookies.get(_txn_cookie(settings))  # type: ignore[arg-type]
    return txn_id, signin.transactions.get(txn_id)


@router.post(
    "/start",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def start(
    request: Request,
    response: Response,
    body: ActivationStartRequest,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """Open the invitation link: the Log In screen for the invited email next
    (Continue sends the code), or 2.5 / 2.2b."""
    old_id = request.cookies.get(_txn_cookie(settings))
    signin.transactions.delete(old_id)
    _clear_txn_cookie(response, settings)
    try:
        result = await signin.gateway.start_activation(body.token)
    except _PROVIDER_ERRORS as e:
        return failed(response, settings, signin, None, e, "activation_start")

    audit("activation_start", result=result.status.value)
    if result.status in (ActivationStatus.EXPIRED, ActivationStatus.INVALID):
        return _step(SigninStep.INVITATION_EXPIRED)
    if result.status is ActivationStatus.EXISTING_ACCOUNT:
        masked = SigninTransaction(email=result.email, step=Step.PASSWORD, created_at=now())
        return _step(SigninStep.EXISTING_ACCOUNT, masked)

    txn = SigninTransaction(
        email=result.email,
        step=Step.ACTIVATION_SIGNIN,
        created_at=now(),
        gateway_state=result.state,
        customer_name=result.customer_name,
    )
    txn_id = signin.transactions.create(txn)
    _set_txn_cookie(response, settings, txn_id, signin.config.transaction_ttl_seconds)
    return _current_step(txn)


@router.post(
    "/continue",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def continue_to_method(
    request: Request,
    response: Response,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """Continue on the invitation's Log In screen: on to the method choice (2.6)."""
    _, txn = _txn(request, signin, settings)
    if txn is None or txn.step is not Step.ACTIVATION_SIGNIN:
        return _current_step(txn)
    txn.step = Step.CHOOSE_METHOD
    audit("activation_signin_continued", email_fp=email_fingerprint(txn.email))
    return _current_step(txn)


async def _check_code(
    request: Request,
    response: Response,
    settings: SettingsDep,
    signin: SigninState,
    expected: Step,
    code: str,
    stage: str,
) -> tuple[
    SigninStepResponse | None,
    SigninTransaction | None,
    str | None,
    OtpResult | Literal["exhausted"] | None,
]:
    """2.9: attempt cap reserved before the provider call."""
    txn_id, txn = _txn(request, signin, settings)
    if txn is None or txn.step is not expected:
        return _current_step(txn), None, None, None
    max_attempts = signin.config.max_code_attempts
    if txn.code_attempts >= max_attempts:
        return None, txn, txn_id, "exhausted"
    txn.code_attempts += 1
    try:
        result = await signin.gateway.verify_mfa_enrollment(txn.gateway_state, code)
    except _PROVIDER_ERRORS as e:
        return failed(response, settings, signin, txn_id, e, stage), None, None, None
    return None, txn, txn_id, result


async def _resend(
    request: Request, response: Response, settings: SettingsDep, signin: SigninState, step: Step
) -> SigninStepResponse:
    txn_id, txn = _txn(request, signin, settings)
    if txn is None or txn.step is not step:
        return _current_step(txn)
    wait = signin.config.resend_cooldown_seconds - int(now() - txn.code_sent_at)
    if wait > 0:
        return _step(
            SigninStep(step.value), txn, error=SigninError.RESEND_TOO_SOON, retry_after_seconds=wait
        )
    try:
        txn.gateway_state = await signin.gateway.resend_activation_code(txn.gateway_state)
    except _PROVIDER_ERRORS as e:
        return failed(response, settings, signin, txn_id, e, "activation_resend")
    txn.code_sent_at = now()  # attempts are not reset
    audit("activation_code_resent", email_fp=email_fingerprint(txn.email), step=step.value)
    return _step(SigninStep(step.value), txn, max_attempts=signin.config.max_code_attempts)


@router.post(
    "/method",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("20/minute")  # type: ignore[untyped-decorator]
async def choose_method(
    request: Request,
    response: Response,
    body: ActivationMethodRequest,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """2.6: passkey -> 2.7 (with creation options), password -> 2.8.

    Also accepted from 2.7/2.8 so "Choose a different method" works.
    """
    txn_id, txn = _txn(request, signin, settings)
    allowed = (Step.CHOOSE_METHOD, Step.CREATE_PASSKEY, Step.CREATE_PASSWORD)
    if txn is None or txn.step not in allowed:
        return _current_step(txn)
    txn.method = body.method
    if body.method == "password":
        txn.step = Step.CREATE_PASSWORD
        return _current_step(txn)
    try:
        options = await signin.gateway.passkey_registration_options(txn.gateway_state)
    except _PROVIDER_ERRORS as e:
        return failed(response, settings, signin, txn_id, e, "activation_passkey_options")
    txn.gateway_state = options.state
    txn.step = Step.CREATE_PASSKEY
    return _step(SigninStep.CREATE_PASSKEY, txn, passkey_options=options.options)


@router.post(
    "/passkey",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def create_passkey(
    request: Request,
    response: Response,
    body: SigninPasskeyRequest,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """2.7: the new passkey is held and the code emailed; 2.9 saves it."""
    txn_id, txn = _txn(request, signin, settings)
    if txn is None or txn.step is not Step.CREATE_PASSKEY:
        return _current_step(txn)
    try:
        result = await signin.gateway.register_passkey(txn.gateway_state, body.credential)
    except _PROVIDER_ERRORS as e:
        return failed(response, settings, signin, txn_id, e, "activation_passkey")
    if result.status is OtpStatus.OK:
        if signin.transactions.get(txn_id) is not txn or txn.step is not Step.CREATE_PASSKEY:
            return _current_step(signin.transactions.get(txn_id))
        txn.gateway_state = result.state
        txn.step = Step.ENROLL_MFA
        txn.code_attempts = 0
        txn.code_sent_at = now()
        audit("activation_passkey_created", email_fp=email_fingerprint(txn.email))
        return _step(
            SigninStep.ENROLL_MFA,
            txn,
            has_passkey=True,
            max_attempts=signin.config.max_code_attempts,
        )
    audit("activation_passkey", email_fp=email_fingerprint(txn.email), result="failed")
    # 2.10: back to the method choice with the passkey marked unavailable.
    txn.step = Step.CHOOSE_METHOD
    txn.passkey_failed = True
    return _current_step(txn)


@router.post(
    "/back",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("20/minute")  # type: ignore[untyped-decorator]
async def back_to_method(
    request: Request,
    response: Response,
    body: ActivationBackRequest,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """2.7/2.8 "Choose a different method" (and 2.10 when this browser cannot
    create a passkey): back to the method choice."""
    txn_id, txn = _txn(request, signin, settings)
    if txn is None or txn.step not in (Step.CREATE_PASSKEY, Step.CREATE_PASSWORD):
        return _current_step(txn)
    txn.step = Step.CHOOSE_METHOD
    if body.passkey_unavailable:
        txn.passkey_failed = True
    return _current_step(txn)


@router.post(
    "/password",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def create_password(
    request: Request,
    response: Response,
    body: NewPasswordRequest,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """2.8: the password is checked and held, and the code emailed; 2.9 saves it."""
    txn_id, txn = _txn(request, signin, settings)
    if txn is None or txn.step is not Step.CREATE_PASSWORD:
        return _current_step(txn)
    try:
        result = await signin.gateway.set_initial_password(txn.gateway_state, body.password)
    except _PROVIDER_ERRORS as e:
        return failed(response, settings, signin, txn_id, e, "activation_password")
    if not result.ok:
        return _step(
            SigninStep.CREATE_PASSWORD,
            txn,
            error=SigninError.PASSWORD_POLICY,
            failed_rules=result.failed_rules,
        )
    if signin.transactions.get(txn_id) is not txn or txn.step is not Step.CREATE_PASSWORD:
        return _current_step(signin.transactions.get(txn_id))
    txn.gateway_state = result.state
    txn.step = Step.ENROLL_MFA
    txn.code_attempts = 0
    txn.code_sent_at = now()
    audit("activation_password_created", email_fp=email_fingerprint(txn.email))
    return _step(SigninStep.ENROLL_MFA, txn, max_attempts=signin.config.max_code_attempts)


@router.post(
    "/mfa",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def enroll_mfa(
    request: Request,
    response: Response,
    body: SigninCodeRequest,
    settings: SettingsDep,
    store: StoreDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """2.9: the emailed code proves the inbox, saves the new passkey or
    password, finishes activation and signs the user in. Too many wrong codes
    disable the link (2.4)."""
    early, txn, txn_id, result = await _check_code(
        request, response, settings, signin, Step.ENROLL_MFA, body.code, "activation_mfa"
    )
    if early is not None:
        return early
    assert txn is not None
    fingerprint = email_fingerprint(txn.email)
    max_attempts = signin.config.max_code_attempts
    identity = result.identity if isinstance(result, OtpResult) else None
    if isinstance(result, OtpResult) and result.status is OtpStatus.OK and identity is not None:
        if signin.transactions.get(txn_id) is not txn:
            return _current_step(None)  # a concurrent request already finished it
        customer = txn.customer_name
        method = "passkey" if txn.method == "passkey" else "password"
        await finish_signin(
            request, response, settings, store, signin, txn_id, identity, f"activation+{method}"
        )
        audit("activation_complete", sub=identity.sub, method=f"{method}+email_code")
        return _step(
            SigninStep.ACCOUNT_READY,
            customer_name=customer or None,
            redirect_to=settings.post_login_path,
        )
    if isinstance(result, OtpResult):
        txn.gateway_state = result.state
    if result == "exhausted" or txn.code_attempts >= max_attempts:
        # 2.4: the attempt is over and nothing was saved; only a new invitation
        # helps. Keep the transaction so "Request a new invitation" needs no typing.
        audit("activation_verification_locked", email_fp=fingerprint)
        txn.step = Step.VERIFICATION_LOCKED
        try:
            # Disable the link so reopening it cannot buy more guesses.
            await signin.gateway.revoke_invitation(txn.gateway_state)
        except _PROVIDER_ERRORS as e:
            return failed(response, settings, signin, txn_id, e, "activation_revoke")
        return _current_step(txn)
    audit(
        "activation_email_code", email_fp=fingerprint, result="invalid", attempt=txn.code_attempts
    )
    return _step(
        SigninStep.ENROLL_MFA,
        txn,
        error=SigninError.INVALID_CODE,
        attempt=txn.code_attempts,
        max_attempts=max_attempts,
        has_passkey=txn.method == "passkey" or None,
    )


@router.post(
    "/mfa/resend",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("3/minute")  # type: ignore[untyped-decorator]
async def resend_mfa(
    request: Request,
    response: Response,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    return await _resend(request, response, settings, signin, Step.ENROLL_MFA)


@router.post(
    "/resend-invitation",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("3/minute")  # type: ignore[untyped-decorator]
async def resend_after_lock(
    request: Request,
    response: Response,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """2.4 "Request a new invitation" (the attempt still knows the email)."""
    txn_id, txn = _txn(request, signin, settings)
    if txn is None or txn.step is not Step.VERIFICATION_LOCKED:
        return _current_step(txn)
    link = None
    if signin.may_email(txn.email):
        try:
            link = await signin.gateway.resend_invitation(txn.gateway_state)
        except _PROVIDER_ERRORS as e:
            return failed(response, settings, signin, txn_id, e, "activation_resend_invitation")
    audit("activation_invitation_resent", email_fp=email_fingerprint(txn.email))
    signin.transactions.delete(txn_id)
    _clear_txn_cookie(response, settings)
    return _step(SigninStep.INVITATION_SENT, dev_link=dev_link_value(link, signin))


@router.post(
    "/request-invitation",
    dependencies=csrf,
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
)
@limiter.limit("3/minute")  # type: ignore[untyped-decorator]
async def request_invitation(
    request: Request,
    response: Response,
    body: RecoveryStartRequest,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """2.5 "Send me a new invitation". The answer never reveals whether the
    email has an invitation."""
    email = str(body.email).strip().lower()
    link = None
    if signin.may_email(email):
        try:
            if signin.config.transport == "okta_js":
                # Okta's own screens cannot reissue a link: the invitation service does.
                # Every outcome (sent, nothing pending, already active) answers the same.
                await request_new_invitation(signin.config, email)
            else:
                identified = await signin.gateway.identify(email)
                link = await signin.gateway.resend_invitation(identified.state)
        except _PROVIDER_ERRORS as e:
            return failed(response, settings, signin, None, e, "activation_request_invitation")
    audit("activation_invitation_requested", email_fp=email_fingerprint(email))
    return _step(SigninStep.INVITATION_SENT, dev_link=dev_link_value(link, signin))


def build_activation_router() -> APIRouter:
    return router
