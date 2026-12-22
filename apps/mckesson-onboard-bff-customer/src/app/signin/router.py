"""Customer sign-in API behind the custom screens: email -> password or passkey -> email code.

The password or the passkey is the first factor, the emailed code the second;
a passkey does not replace the code. Accounts with a passkey choose between the
two (3.3); accounts without one go straight to the password (3.1).

The order is enforced here, server-side, on top of the identity provider's own
authentication policy: a code is only accepted after the password or passkey
has been verified in the same attempt, and those only after the email. A
request for a later step without the earlier ones simply returns the step the
attempt is actually on.

Every POST requires a same-origin request (CSRF), is rate-limited per client,
and is recorded as an audit event. Passwords, codes and tokens are never
logged or returned.
"""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlencode

import httpx
from app.limiter import limiter
from app.logging import get_logger
from app.signin.audience import is_staff_signin
from app.signin.audit import audit, email_fingerprint, mask_email, new_reference
from app.signin.config import EnumerationMode, SigninConfig
from app.signin.gateway import (
    GatewayError,
    IdentifyStatus,
    IdentityGateway,
    OtpStatus,
    PasswordResult,
    PasswordStatus,
    SignedInIdentity,
)
from app.signin.transactions import InMemoryTransactionStore, SigninTransaction, Step, now
from auth_core.session_login import (
    LoginRefused,
    SessionStore,
    Settings,
    TokenSet,
    require_same_origin,
    set_session_cookie,
)
from auth_core.session_login.deps import SettingsDep, StoreDep
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from shared_api.schemas import (
    SigninCodeRequest,
    SigninError,
    SigninIdentifyRequest,
    SigninPasskeyRequest,
    SigninPasswordRequest,
    SigninStep,
    SigninStepResponse,
)

logger = get_logger(__name__)

# Failures of the identity provider (outage, timeout, bad config, the unbuilt
# Okta placeholder). These become the 3.14 screen; anything else is a bug and
# surfaces as a normal 500.
_PROVIDER_ERRORS = (GatewayError, NotImplementedError, httpx.HTTPError, TimeoutError, OSError)

_TXN_COOKIE_SUFFIX = "_signin"
# Covers /auth/signin, /auth/activation and /auth/recovery (one attempt at a time).
_TXN_COOKIE_PATH = "/auth"


@dataclass
class SigninState:
    """Kept on app.state.signin by install_signin."""

    config: SigninConfig
    gateway: IdentityGateway
    transactions: InMemoryTransactionStore
    # Per-recipient cooldown for emails we trigger (invitations, reset links):
    # email fingerprint -> last send time. Stops a distributed caller from
    # flooding one inbox; skipped silently so answers stay generic.
    recent_sends: dict[str, float] = field(default_factory=dict)

    def may_email(self, email: str, cooldown: int = 60) -> bool:
        t = now()
        for key in [k for k, v in self.recent_sends.items() if t - v > cooldown]:
            del self.recent_sends[key]
        key = email_fingerprint(email)
        if key in self.recent_sends:
            return False
        self.recent_sends[key] = t
        return True


def get_signin_state(request: Request) -> SigninState:
    state: SigninState | None = getattr(request.app.state, "signin", None)
    if state is None:
        raise HTTPException(status_code=503, detail="Sign-in is not configured")
    return state


def get_signin_config(request: Request) -> SigninConfig:
    """Sign-in configuration, available even when the customer gateway is not."""
    state: SigninState | None = getattr(request.app.state, "signin", None)
    if state is not None:
        return state.config
    config: SigninConfig | None = getattr(request.app.state, "signin_config", None)
    if config is None:
        raise HTTPException(status_code=503, detail="Sign-in is not configured")
    return config


def _txn_cookie(settings: Settings) -> str:
    return f"{settings.cookie_name}{_TXN_COOKIE_SUFFIX}"


def _set_txn_cookie(response: Response, settings: Settings, txn_id: str, ttl: int) -> None:
    response.set_cookie(
        _txn_cookie(settings),
        txn_id,
        max_age=ttl,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path=_TXN_COOKIE_PATH,
    )


def _clear_txn_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(_txn_cookie(settings), path=_TXN_COOKIE_PATH)
    # Earlier builds scoped the cookie to /auth/signin; clear that one too.
    response.delete_cookie(_txn_cookie(settings), path="/auth/signin")


def _step(
    step: SigninStep, txn: SigninTransaction | None = None, **extra: object
) -> SigninStepResponse:
    masked = mask_email(txn.email) if txn is not None else None
    return SigninStepResponse(step=step, masked_email=masked, **extra)  # type: ignore[arg-type]


def _current_step(txn: SigninTransaction | None) -> SigninStepResponse:
    if txn is None:
        return _step(SigninStep.EMAIL)
    # Transaction steps share their names with the screen steps.
    extra: dict[str, object] = {}
    if txn.step in (Step.PASSWORD, Step.PASSKEY):
        extra["has_passkey"] = txn.has_passkey
    if txn.step is Step.PASSWORD and txn.lost_passkey:
        extra["lost_passkey"] = True
    if txn.step is Step.REPLACE_PASSKEY and txn.passkey_failed:
        # 3.12: the new passkey could not be created; retry or "Not now".
        extra["error"] = SigninError.PASSKEY_FAILED
    if txn.step in (Step.OKTA_IDX, Step.OKTA_IDX_ACTIVATION, Step.OKTA_IDX_RECOVERY):
        # The browser is signing in with Okta directly: nothing server-side to resume.
        return _step(SigninStep.EMAIL)
    if txn.step is Step.ENROLL_MFA and txn.has_passkey:
        # 2.9 with a new passkey held: the screen says so.
        extra["has_passkey"] = True
    if txn.customer_name:
        extra["customer_name"] = txn.customer_name
    if txn.step is Step.CREATE_PASSKEY and txn.passkey_failed:
        # 2.10: the passkey step offers a retry or continuing without one.
        extra["error"] = SigninError.PASSKEY_FAILED
    if txn.step is Step.ACTIVATION_SIGNIN:
        # The invitation's Log In screen fills in the email it was sent to.
        extra["email"] = txn.email
    return _step(SigninStep(txn.step.value), txn, **extra)


def staff_redirect_target(config: SigninConfig, email: str) -> str:
    """The staff app sign-in URL with the email as login_hint."""
    sep = "&" if "?" in config.staff_signin_url else "?"
    return f"{config.staff_signin_url}{sep}{urlencode({'login_hint': email})}"


class SigninRefusedError(HTTPException):
    """The session backend refused the signed-in user (`LoginRefused` is the cause).

    Still a plain 403 for the gateway routes; /auth/signin/okta/complete catches it
    and answers the failed screen with a support reference instead.
    """

    def __init__(self) -> None:
        super().__init__(status_code=403, detail="Forbidden")


async def finish_signin(
    request: Request,
    response: Response,
    settings: Settings,
    store: SessionStore,
    signin: SigninState,
    txn_id: str | None,
    identity: SignedInIdentity,
    method: str,
) -> None:
    """End the attempt, issue a fresh session id (no fixation), set the cookie."""
    signin.transactions.delete(txn_id)
    _clear_txn_cookie(response, settings)
    old_session = request.cookies.get(settings.cookie_name)
    if old_session:
        # In-memory sessions only: a session kept in the database ends at its own timeouts.
        store.delete(old_session)
    # The session lives wherever the session backend keeps it (memory by default).
    backend = request.app.state.session_login.backend
    try:
        session_id = await backend.login(*_claims_and_tokens(identity))
    except LoginRefused as e:
        logger.warning("signin_refused", reason=str(e))
        raise SigninRefusedError from e
    set_session_cookie(response, settings, session_id, max_age=backend.cookie_max_age())
    audit("customer_login", sub=identity.sub, method=method, gateway=signin.gateway.name)


# Module level on purpose: slowapi registers a limit each time a handler is
# decorated, so building this per app would multiply the limits.
router = APIRouter(prefix="/auth/signin", tags=["auth"])
csrf = [Depends(require_same_origin)]


def failed(
    response: Response,
    settings: Settings,
    signin: SigninState,
    txn_id: str | None,
    error: Exception,
    stage: str,
) -> SigninStepResponse:
    """3.14: something the user cannot fix. Log it against a support reference."""
    reference = new_reference(signin.config.reference_prefix)
    logger.error(
        "signin_gateway_error",
        reference=reference,
        stage=stage,
        gateway=signin.gateway.name,
        error_type=type(error).__name__,
        # Only our own GatewayError text is logged: provider exceptions can carry
        # URLs, response bodies or state handles.
        detail=str(error) if isinstance(error, GatewayError) else None,
    )
    audit("signin_failed", reference=reference, stage=stage)
    signin.transactions.delete(txn_id)
    _clear_txn_cookie(response, settings)
    return _step(SigninStep.FAILED, reference=reference)


def moved_on(
    signin: SigninState, txn_id: str | None, txn: SigninTransaction, expected: Step
) -> bool:
    """A concurrent request moved this attempt on (or ended it) while ours was
    waiting for the provider. Its late answer must then change nothing."""
    return signin.transactions.get(txn_id) is not txn or txn.step is not expected


def failed_unless_moved_on(
    response: Response,
    settings: Settings,
    signin: SigninState,
    txn_id: str | None,
    txn: SigninTransaction,
    expected: Step,
    error: Exception,
    stage: str,
) -> SigninStepResponse:
    """A provider failure ends the attempt (3.14), unless a concurrent request
    has already moved it on: a stale request must not delete that progress."""
    if moved_on(signin, txn_id, txn, expected):
        logger.warning(
            "stale_signin_request_failed",
            stage=stage,
            gateway=signin.gateway.name,
            error_type=type(error).__name__,
        )
        return _current_step(signin.transactions.get(txn_id))
    return failed(response, settings, signin, txn_id, error, stage)


def one_at_a_time(
    handler: Callable[..., Awaitable[SigninStepResponse]],
) -> Callable[..., Awaitable[SigninStepResponse]]:
    """Run at most one request of the same kind per attempt at a time.

    A duplicate (double click, second tab) arriving while the first waits on the provider is
    answered with the current step and never reaches the provider: replaying the state handle
    the first request consumed would fail and end a good attempt (3.14)."""

    @functools.wraps(handler)
    async def wrapper(*args: object, **kwargs: object) -> SigninStepResponse:
        request = kwargs["request"]
        settings = kwargs["settings"]
        signin = kwargs["signin"]
        assert isinstance(request, Request) and isinstance(signin, SigninState)
        txn = signin.transactions.get(request.cookies.get(_txn_cookie(settings)))  # type: ignore[arg-type]
        if txn is None:
            return await handler(*args, **kwargs)
        name = handler.__name__
        if name in txn.in_flight:
            logger.warning("signin_duplicate_request_refused", handler=name)
            return _current_step(txn)
        txn.in_flight.add(name)
        try:
            return await handler(*args, **kwargs)
        finally:
            txn.in_flight.discard(name)

    return wrapper


@router.get("/state", response_model=SigninStepResponse, response_model_exclude_none=True)
async def state(
    request: Request,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """Which step the current attempt is on (lets the screens survive a refresh)."""
    txn = signin.transactions.get(request.cookies.get(_txn_cookie(settings)))
    return _current_step(txn)


@router.post(
    "/identify",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def identify(
    request: Request,
    response: Response,
    body: SigninIdentifyRequest,
    settings: SettingsDep,
    config: SigninConfig = Depends(get_signin_config),
) -> SigninStepResponse:
    # A new email always starts a new attempt.
    existing: SigninState | None = getattr(request.app.state, "signin", None)
    if existing is not None:
        existing.transactions.delete(request.cookies.get(_txn_cookie(settings)))
    _clear_txn_cookie(response, settings)

    email = str(body.email).strip().lower()
    fingerprint = email_fingerprint(email)
    if await is_staff_signin(config, email):
        # Staff never use these screens: hand off to the staff app, which signs
        # them in through McKesson's identity provider (separate Okta org).
        # This works even when the customer gateway is unavailable. A database that cannot answer
        # (an error or a 2 s timeout) falls back to the staff-domain list.
        audit("signin_staff_redirect", email_fp=fingerprint)
        return _step(SigninStep.STAFF, redirect_to=staff_redirect_target(config, email))
    # Customer steps need the identity provider (503 until it is configured).
    signin = get_signin_state(request)
    try:
        result = await signin.gateway.identify(email)
    except _PROVIDER_ERRORS as e:
        return failed(response, settings, signin, None, e, "identify")

    explicit = signin.config.enumeration_mode is EnumerationMode.EXPLICIT
    audit("signin_identify", email_fp=fingerprint, result=result.status.value)

    if result.status is IdentifyStatus.UNKNOWN and explicit:
        return _step(SigninStep.NOT_FOUND)
    if result.status is IdentifyStatus.LOCKED and explicit:
        return _step(SigninStep.LOCKED)
    if result.status is IdentifyStatus.NOT_ACTIVATED and explicit:
        # 3.16: keep the attempt so "Resend my invitation" needs no re-typing.
        txn = SigninTransaction(
            email=email, step=Step.NOT_ACTIVATED, created_at=now(), gateway_state=result.state
        )
        txn_id = signin.transactions.create(txn)
        _set_txn_cookie(response, settings, txn_id, signin.config.transaction_ttl_seconds)
        return _step(SigninStep.NOT_ACTIVATED, txn)

    # Known account, or generic mode (unknown, locked and not-yet-activated
    # accounts look identical to known ones until the first factor).
    generic = not explicit
    txn = SigninTransaction(
        email=email,
        # Explicit mode: accounts with a passkey choose password or passkey
        # (3.3), others go straight to the password (3.1).
        # Generic mode: everyone gets the choice, so the step never reveals
        # whether (or how) an account exists.
        step=Step.PASSKEY if result.has_passkey or generic else Step.PASSWORD,
        created_at=now(),
        gateway_state=result.state,
        unknown_account=result.status in (IdentifyStatus.UNKNOWN, IdentifyStatus.NOT_ACTIVATED),
        has_passkey=result.has_passkey or generic,
    )
    txn_id = signin.transactions.create(txn)
    _set_txn_cookie(response, settings, txn_id, signin.config.transaction_ttl_seconds)
    return _current_step(txn)


@router.post(
    "/password",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
@one_at_a_time
async def password(
    request: Request,
    response: Response,
    body: SigninPasswordRequest,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.PASSWORD:
        # No attempt, or the password is already done: report where we are.
        return _current_step(txn)

    fingerprint = email_fingerprint(txn.email)
    generic = signin.config.enumeration_mode is EnumerationMode.GENERIC
    try:
        # Unknown accounts (generic mode only) still go through the gateway so
        # both paths do comparable work; the gateway rejects them.
        result = await signin.gateway.verify_password(txn.gateway_state, body.password)
    except _PROVIDER_ERRORS as e:
        return failed_unless_moved_on(
            response, settings, signin, txn_id, txn, Step.PASSWORD, e, "password"
        )
    if moved_on(signin, txn_id, txn, Step.PASSWORD):
        # A concurrent request switched method or reached the code meanwhile.
        return _current_step(signin.transactions.get(txn_id))
    if txn.unknown_account and result.status is PasswordStatus.OK:
        # Defence in depth: an unknown account can never pass.
        result = PasswordResult(PasswordStatus.INVALID, result.state)

    audit("signin_password", email_fp=fingerprint, result=result.status.value)
    if result.status is PasswordStatus.LOCKED and generic:
        # Generic mode must not reveal that the account exists, so a lock looks
        # like a wrong password. Okta's own lockout still protects the account.
        audit("signin_locked", email_fp=fingerprint, shown_as="invalid_password")
        return _step(
            SigninStep.PASSWORD,
            txn,
            error=SigninError.INVALID_PASSWORD,
            has_passkey=txn.has_passkey,
        )
    if result.status is PasswordStatus.LOCKED:
        audit("signin_locked", email_fp=fingerprint)
        signin.transactions.delete(txn_id)
        _clear_txn_cookie(response, settings)
        return _step(SigninStep.LOCKED)
    if result.status is PasswordStatus.INVALID:
        txn.gateway_state = result.state
        return _step(
            SigninStep.PASSWORD,
            txn,
            error=SigninError.INVALID_PASSWORD,
            has_passkey=txn.has_passkey,
            lost_passkey=txn.lost_passkey or None,
        )

    txn.gateway_state = result.state
    return _to_code(txn, signin, "password")


def _to_code(txn: SigninTransaction, signin: SigninState, method: str) -> SigninStepResponse:
    """The first factor passed and the gateway emailed the code: the second factor (3.4)."""
    txn.step = Step.CODE
    txn.method = method
    txn.code_attempts = 0
    txn.code_sent_at = now()
    audit("signin_code_sent", email_fp=email_fingerprint(txn.email), first_factor=method)
    return _step(SigninStep.CODE, txn, max_attempts=signin.config.max_code_attempts)


@router.post(
    "/code",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
@one_at_a_time
async def code(
    request: Request,
    response: Response,
    body: SigninCodeRequest,
    settings: SettingsDep,
    store: StoreDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.CODE:
        # Enforces the order: no code without a verified password or passkey first.
        if txn is not None:
            audit("signin_order_violation", email_fp=email_fingerprint(txn.email))
        return _current_step(txn)

    fingerprint = email_fingerprint(txn.email)
    max_attempts = signin.config.max_code_attempts
    if txn.code_attempts >= max_attempts:
        return _end_attempt(response, settings, signin, txn_id, fingerprint)
    # Reserve the attempt BEFORE awaiting the provider, so concurrent requests
    # on one attempt cannot each get a free guess past the cap.
    txn.code_attempts += 1
    attempt = txn.code_attempts
    try:
        result = await signin.gateway.verify_code(txn.gateway_state, body.code)
    except _PROVIDER_ERRORS as e:
        return failed_unless_moved_on(response, settings, signin, txn_id, txn, Step.CODE, e, "code")

    if result.status is OtpStatus.OK and result.identity is not None:
        if moved_on(signin, txn_id, txn, Step.CODE):
            # A concurrent request already finished (or ended) this attempt:
            # one attempt mints at most one session.
            return _current_step(signin.transactions.get(txn_id))
        if txn.lost_passkey and txn.method == "password":
            if txn.step is not Step.CODE:
                # A concurrent code already moved this attempt on to 3.12.
                return _current_step(txn)
            return _to_replace_passkey(txn, signin, result.identity, result.state)
        await finish_signin(
            request,
            response,
            settings,
            store,
            signin,
            txn_id,
            result.identity,
            f"{txn.method or 'password'}+email_code",
        )
        return _step(SigninStep.DONE, redirect_to=settings.post_login_path)

    txn.gateway_state = result.state
    if result.status is OtpStatus.EXPIRED:
        # Not the user's guess that was wrong: give the attempt back and ask
        # them to resend.
        txn.code_attempts = max(0, txn.code_attempts - 1)
        audit("signin_code", email_fp=fingerprint, result="expired")
        return _step(
            SigninStep.CODE, txn, error=SigninError.CODE_EXPIRED, max_attempts=max_attempts
        )

    audit("signin_code", email_fp=fingerprint, result="invalid", attempt=attempt)
    if attempt >= max_attempts:
        return _end_attempt(response, settings, signin, txn_id, fingerprint)
    return _step(
        SigninStep.CODE,
        txn,
        error=SigninError.INVALID_CODE,
        attempt=attempt,
        max_attempts=max_attempts,
    )


def _end_attempt(
    response: Response,
    settings: Settings,
    signin: SigninState,
    txn_id: str | None,
    fingerprint: str,
) -> SigninStepResponse:
    """Too many wrong codes: end the attempt (3.14 with a reference)."""
    reference = new_reference(signin.config.reference_prefix)
    audit("signin_code_attempts_exhausted", email_fp=fingerprint, reference=reference)
    signin.transactions.delete(txn_id)
    _clear_txn_cookie(response, settings)
    return _step(SigninStep.FAILED, reference=reference)


@router.post(
    "/code/resend",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("3/minute")  # type: ignore[untyped-decorator]
async def resend(
    request: Request,
    response: Response,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.CODE:
        return _current_step(txn)

    wait = signin.config.resend_cooldown_seconds - int(now() - txn.code_sent_at)
    if wait > 0:
        return _step(
            SigninStep.CODE, txn, error=SigninError.RESEND_TOO_SOON, retry_after_seconds=wait
        )
    try:
        txn.gateway_state = await signin.gateway.resend_code(txn.gateway_state)
    except _PROVIDER_ERRORS as e:
        return failed(response, settings, signin, txn_id, e, "resend")
    # Attempts are NOT reset by a resend, so resending cannot extend guessing.
    txn.code_sent_at = now()
    audit("signin_code_resent", email_fp=email_fingerprint(txn.email))
    return _step(SigninStep.CODE, txn, max_attempts=signin.config.max_code_attempts)


@router.post("/cancel", status_code=204, dependencies=csrf)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def cancel(
    request: Request,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> Response:
    """'Use a different email': drop the attempt."""
    signin.transactions.delete(request.cookies.get(_txn_cookie(settings)))
    response = Response(status_code=204)
    _clear_txn_cookie(response, settings)
    return response


class _MethodRequest(BaseModel):
    method: Literal["password", "passkey"]


@router.post(
    "/method",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("20/minute")  # type: ignore[untyped-decorator]
async def switch_method(
    request: Request,
    response: Response,
    body: _MethodRequest,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """3.1 "Use a passkey instead" / 3.3 "Use my password"."""
    txn = signin.transactions.get(request.cookies.get(_txn_cookie(settings)))
    if txn is None or txn.step not in (Step.PASSWORD, Step.PASSKEY):
        return _current_step(txn)
    if body.method == "passkey" and not txn.has_passkey:
        return _current_step(txn)  # no passkey on this account: stay on the password
    txn.step = Step.PASSKEY if body.method == "passkey" else Step.PASSWORD
    if body.method == "passkey":
        txn.lost_passkey = False  # back to the passkey after all: nothing to replace
    return _current_step(txn)


@router.post(
    "/passkey/lost",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("20/minute")  # type: ignore[untyped-decorator]
async def passkey_lost(
    request: Request,
    response: Response,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """3.11 "Can't use your passkey?": log in with the password instead. After the
    code, a new passkey that replaces the lost one is offered (3.12)."""
    txn = signin.transactions.get(request.cookies.get(_txn_cookie(settings)))
    if txn is None or txn.step not in (Step.PASSWORD, Step.PASSKEY) or not txn.has_passkey:
        return _current_step(txn)
    txn.step = Step.PASSWORD
    txn.lost_passkey = True
    audit("signin_passkey_lost", email_fp=email_fingerprint(txn.email))
    return _current_step(txn)


def _to_replace_passkey(
    txn: SigninTransaction,
    signin: SigninState,
    identity: SignedInIdentity,
    state: dict[str, object],
) -> SigninStepResponse:
    """Both factors passed after a lost passkey: hold the identity and offer a new
    passkey (3.12). The session starts once it is set up or skipped."""
    txn.step = Step.REPLACE_PASSKEY
    txn.held_identity = identity
    txn.gateway_state = dict(state)
    txn.passkey_failed = False
    # A fresh window for this last step, so a slow code does not leave it seconds to live.
    txn.created_at = now()
    txn.ttl_seconds = signin.config.replace_passkey_ttl_seconds
    audit("signin_passkey_replacement_offered", email_fp=email_fingerprint(txn.email))
    return _step(SigninStep.REPLACE_PASSKEY, txn)


def _replacement_failed(
    txn: SigninTransaction, signin: SigninState, stage: str, error: Exception | None = None
) -> SigninStepResponse:
    """3.12: the new passkey could not be set up. The customer is already verified,
    so offer a retry or "Not now" rather than ending the attempt."""
    txn.passkey_failed = True
    if error is not None:
        logger.error(
            "signin_passkey_replacement_failed",
            stage=stage,
            gateway=signin.gateway.name,
            error_type=type(error).__name__,
        )
    audit("signin_passkey_replaced", email_fp=email_fingerprint(txn.email), result="failed")
    return _step(SigninStep.REPLACE_PASSKEY, txn, error=SigninError.PASSKEY_FAILED)


@router.post(
    "/passkey/replace/options",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def passkey_replace_options(
    request: Request,
    response: Response,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """3.12 "Set up a passkey": WebAuthn creation options for the new passkey."""
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.REPLACE_PASSKEY:
        return _current_step(txn)
    try:
        result = await signin.gateway.passkey_replacement_options(txn.gateway_state)
    except _PROVIDER_ERRORS as e:
        if moved_on(signin, txn_id, txn, Step.REPLACE_PASSKEY):
            return _current_step(signin.transactions.get(txn_id))
        return _replacement_failed(txn, signin, "passkey_replace_options", e)
    if moved_on(signin, txn_id, txn, Step.REPLACE_PASSKEY):
        return _current_step(signin.transactions.get(txn_id))
    txn.gateway_state = result.state
    return _step(SigninStep.REPLACE_PASSKEY, txn, passkey_options=result.options)


@router.post(
    "/passkey/replace",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
@one_at_a_time
async def passkey_replace(
    request: Request,
    response: Response,
    body: SigninPasskeyRequest,
    settings: SettingsDep,
    store: StoreDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """3.12: save the new passkey (the old ones are removed), then sign in."""
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.REPLACE_PASSKEY or txn.held_identity is None:
        return _current_step(txn)
    if "passkey_replace_skip" in txn.in_flight:
        # "Not now" is signing this attempt in: the old passkeys must stay (3.12).
        logger.warning("signin_duplicate_request_refused", handler="passkey_replace")
        return _current_step(txn)
    identity = txn.held_identity
    try:
        result = await signin.gateway.replace_passkey(txn.gateway_state, body.credential)
    except _PROVIDER_ERRORS as e:
        if moved_on(signin, txn_id, txn, Step.REPLACE_PASSKEY):
            return _current_step(signin.transactions.get(txn_id))
        return _replacement_failed(txn, signin, "passkey_replace", e)
    if moved_on(signin, txn_id, txn, Step.REPLACE_PASSKEY):
        # "Not now" cannot sign this attempt in while a replacement is in flight (it is refused
        # above), so this is an attempt that ended (expired or was removed) while Okta was
        # swapping the passkeys. The change is done in Okta, so say so in the audit trail; the
        # customer signs in again. Only when the record is really gone: if it is still there
        # something else moved it on, and that path audits itself.
        if result.status is OtpStatus.OK and signin.transactions.get(txn_id) is None:
            audit(
                "signin_passkey_replaced",
                email_fp=email_fingerprint(txn.email),
                result="ok_not_signed_in",
            )
            logger.warning(
                "signin_passkey_replaced_after_attempt_ended",
                idp_user_id=str(txn.gateway_state.get("okta_user_id") or "") or None,
            )
        return _current_step(signin.transactions.get(txn_id))
    txn.gateway_state = result.state  # the challenge is spent either way
    if result.status is not OtpStatus.OK:
        return _replacement_failed(txn, signin, "passkey_replace")
    audit("signin_passkey_replaced", email_fp=email_fingerprint(txn.email), result="ok")
    return await _finish_replacement(
        request, response, settings, store, signin, txn_id, txn, identity
    )


@router.post(
    "/passkey/replace/skip",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
@one_at_a_time
async def passkey_replace_skip(
    request: Request,
    response: Response,
    settings: SettingsDep,
    store: StoreDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """3.12 "Not now": sign in without a new passkey. The old one stays on the account."""
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.REPLACE_PASSKEY or txn.held_identity is None:
        return _current_step(txn)
    if "passkey_replace" in txn.in_flight:
        # A replacement is waiting on the provider: do not sign in over it.
        logger.warning("signin_duplicate_request_refused", handler="passkey_replace_skip")
        return _current_step(txn)
    audit("signin_passkey_replacement_skipped", email_fp=email_fingerprint(txn.email))
    return await _finish_replacement(
        request, response, settings, store, signin, txn_id, txn, txn.held_identity
    )


async def _finish_replacement(
    request: Request,
    response: Response,
    settings: Settings,
    store: SessionStore,
    signin: SigninState,
    txn_id: str | None,
    txn: SigninTransaction,
    identity: SignedInIdentity,
) -> SigninStepResponse:
    txn.held_identity = None
    await finish_signin(
        request, response, settings, store, signin, txn_id, identity, "password+email_code"
    )
    return _step(SigninStep.DONE, redirect_to=settings.post_login_path)


@router.post(
    "/passkey/options",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def passkey_options(
    request: Request,
    response: Response,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """3.3: WebAuthn request options (a fresh challenge) for this attempt."""
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.PASSKEY:
        return _current_step(txn)
    try:
        result = await signin.gateway.passkey_signin_options(txn.gateway_state)
    except _PROVIDER_ERRORS as e:
        return failed_unless_moved_on(
            response, settings, signin, txn_id, txn, Step.PASSKEY, e, "passkey_options"
        )
    if moved_on(signin, txn_id, txn, Step.PASSKEY):
        # Late options must not overwrite the state a passkey or password
        # already moved on to the code with.
        return _current_step(signin.transactions.get(txn_id))
    txn.gateway_state = result.state
    options = result.options
    if signin.config.enumeration_mode is EnumerationMode.GENERIC:
        # The credential ids of a real account would prove it exists and has a passkey. Every
        # caller gets the same shape: the browser then offers the passkeys it holds itself.
        options = {**options, "allowCredentials": []}
    return _step(SigninStep.PASSKEY, txn, passkey_options=options, has_passkey=True)


@router.post(
    "/passkey",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
@one_at_a_time
async def passkey_signin(
    request: Request,
    response: Response,
    body: SigninPasskeyRequest,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """3.3: check the passkey assertion (the first factor). OK: the code is
    emailed and the attempt moves on to it (3.4), as after a password."""
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.PASSKEY:
        return _current_step(txn)
    fingerprint = email_fingerprint(txn.email)
    max_attempts = signin.config.max_code_attempts
    if txn.code_attempts >= max_attempts:
        return _end_attempt(response, settings, signin, txn_id, fingerprint)
    txn.code_attempts += 1  # reserved before the provider call
    try:
        result = await signin.gateway.verify_passkey_signin(txn.gateway_state, body.credential)
    except _PROVIDER_ERRORS as e:
        return failed_unless_moved_on(
            response, settings, signin, txn_id, txn, Step.PASSKEY, e, "passkey"
        )
    if moved_on(signin, txn_id, txn, Step.PASSKEY):
        # A concurrent request already moved (or ended) this attempt.
        return _current_step(signin.transactions.get(txn_id))
    txn.gateway_state = result.state  # the challenge is spent either way
    if result.status is OtpStatus.OK and not txn.unknown_account:
        audit("signin_passkey", email_fp=fingerprint, result="ok")
        return _to_code(txn, signin, "passkey")
    audit("signin_passkey", email_fp=fingerprint, result="failed", attempt=txn.code_attempts)
    if txn.code_attempts >= max_attempts:
        return _end_attempt(response, settings, signin, txn_id, fingerprint)
    return _step(SigninStep.PASSKEY, txn, error=SigninError.PASSKEY_FAILED, has_passkey=True)


@router.post(
    "/resend-invitation",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("3/minute")  # type: ignore[untyped-decorator]
async def resend_invitation(
    request: Request,
    response: Response,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> SigninStepResponse:
    """3.16 "Resend my invitation"."""
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None or txn.step is not Step.NOT_ACTIVATED:
        return _current_step(txn)
    if signin.may_email(txn.email):
        try:
            await signin.gateway.resend_invitation(txn.gateway_state)
        except _PROVIDER_ERRORS as e:
            return failed(response, settings, signin, txn_id, e, "resend_invitation")
    audit("signin_invitation_resent", email_fp=email_fingerprint(txn.email))
    signin.transactions.delete(txn_id)
    _clear_txn_cookie(response, settings)
    return _step(SigninStep.INVITATION_SENT)


def build_signin_router() -> APIRouter:
    return router


def _claims_and_tokens(identity: SignedInIdentity) -> tuple[dict[str, object], TokenSet]:
    """What a hosted Okta login hands the session backend, rebuilt from a signed-in identity."""
    claims: dict[str, object] = {
        "sub": identity.sub,
        "uid": identity.idp_user_id,
        "email": identity.email,
        "name": identity.name,
        "groups": list(identity.groups),
        "org_id": identity.org_id,
    }
    tokens = TokenSet(
        access_token=identity.access_token,
        id_token="",
        refresh_token=identity.refresh_token,
        expires_in=identity.expires_in,
    )
    return claims, tokens
