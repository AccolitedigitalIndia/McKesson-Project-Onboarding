"""okta_js sign-in transport: the browser signs in with Okta (okta-auth-js), the BFF finishes it.

The browser drives Okta Identity Engine itself (password, email code). The BFF
only does the two things that must not happen in the browser:

* start: open a server-side attempt (HttpOnly cookie, a `state` echoed back by the
  browser) and hand staff addresses to the staff app, exactly like
  /auth/signin/identify;
* complete: redeem the interaction code with the client secret, verify the ID
  token, check that the token is for the address the attempt started with (and
  not a staff address), and create the session through the same `finish_signin`
  as every other sign-in, so there is one place sessions are issued. A session
  backend that refuses the user (session-core: not active yet) is the failed
  screen with a support reference. A sign-in never activates anyone (ADR-0006); only the end of
  an activation attempt (sign-up completed) does, just before the session is issued.

Activation attempts (/activation/start, an invitee opening an email link) have no
start address, so there is nothing to compare the token with: the verified ID
token, the staff-domain and empty-claim checks, the state binding and single use
decide who signs in, and the emailed code Okta asks for is what stops someone
activating another invitee's token. They live `SIGNIN_ACTIVATION_TTL_SECONDS`
(longer than a sign-in attempt: setting up an account takes a while).

The `state` only proves the same browser called /start; it does not bind the
interaction code to the attempt (Okta's code is bound to the PKCE verifier the
browser holds). Who signed in is therefore checked on the verified ID token.

Selected with SIGNIN_TRANSPORT=okta_js. DPoP must be off (refused at startup).
Interaction codes, PKCE verifiers and tokens are never logged or returned.
"""

from __future__ import annotations

import asyncio
import secrets
import time

import httpx
from app.data import onboard_users
from app.limiter import limiter
from app.logging import get_logger
from app.signin.audience import completion_refusal, is_staff_signin
from app.signin.audit import audit, email_fingerprint
from app.signin.config import EnumerationMode, SigninConfig
from app.signin.gateway import SignedInIdentity
from app.signin.passkey_replacement import missing_factors
from app.signin.router import (
    SigninRefusedError,
    SigninState,
    _clear_txn_cookie,
    _current_step,
    _set_txn_cookie,
    _step,
    _txn_cookie,
    csrf,
    failed,
    finish_signin,
    get_signin_config,
    get_signin_state,
    staff_redirect_target,
)
from app.signin.transactions import SigninTransaction, Step, now
from auth_core.oidc import auth_context_from_claims, verify_oidc_token
from auth_core.session_login import TokenError
from auth_core.session_login.deps import ClientFactoryDep, SettingsDep, StoreDep
from auth_core.session_login.oidc_client import exchange_interaction_code
from authz_core import public
from fastapi import APIRouter, Depends, Request, Response
from jwt.exceptions import InvalidTokenError, PyJWKClientError
from shared_api.schemas import (
    OktaCompleteRequest,
    OktaStartRequest,
    OktaStartResponse,
    SigninStep,
    SigninStepResponse,
)
from sqlalchemy.exc import SQLAlchemyError

logger = get_logger(__name__)

_STATE_KEY = "okta_state"

# Provider failures of the exchange or the ID token check: all become the 3.14 screen.
_COMPLETE_ERRORS = (
    TokenError,
    InvalidTokenError,
    PyJWKClientError,
    httpx.HTTPError,
    TimeoutError,
    OSError,
    ValueError,
)

router = APIRouter(prefix="/auth/signin/okta", tags=["auth"])


@router.post(
    "/start",
    response_model=OktaStartResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
@public
async def start(
    request: Request,
    response: Response,
    body: OktaStartRequest,
    settings: SettingsDep,
    config: SigninConfig = Depends(get_signin_config),
) -> OktaStartResponse:
    """Begin an attempt: staff go to the staff app, customers get a `state` to echo back."""
    existing: SigninState | None = getattr(request.app.state, "signin", None)
    if existing is not None:
        existing.transactions.delete(request.cookies.get(_txn_cookie(settings)))
    _clear_txn_cookie(response, settings)

    email = str(body.email).strip().lower()
    fingerprint = email_fingerprint(email)
    onboard_users.share_lookup()  # one database query for both questions below
    if await is_staff_signin(config, email):
        audit("signin_staff_redirect", email_fp=fingerprint)
        logger.info("okta_idx_started", outcome="staff_redirect", email_fingerprint=fingerprint)
        return OktaStartResponse(step="staff", redirect_to=staff_redirect_target(config, email))

    signin = get_signin_state(request)
    # Explicit mode: only an active account goes on to the password step; anyone else gets the
    # 0.2 "We couldn't find your account" screen. Unknown (no database, database error) goes on.
    if config.enumeration_mode is EnumerationMode.EXPLICIT:
        if await onboard_users.has_active_account(email) is False:
            audit("signin_identify", email_fp=fingerprint, result="unknown")
            logger.info("okta_idx_started", outcome="not_found", email_fingerprint=fingerprint)
            return OktaStartResponse(step="not_found")
    state = secrets.token_urlsafe(32)
    txn = SigninTransaction(
        email=email,
        step=Step.OKTA_IDX,
        created_at=now(),
        gateway_state={_STATE_KEY: state},
    )
    txn_id = signin.transactions.create(txn)
    _set_txn_cookie(response, settings, txn_id, signin.config.transaction_ttl_seconds)
    logger.info("okta_idx_started", outcome="idx", email_fingerprint=fingerprint)
    return OktaStartResponse(step="idx", state=state)


@router.post("/lost-passkey", status_code=204, dependencies=csrf)
@limiter.limit("20/minute")  # type: ignore[untyped-decorator]
@public
async def lost_passkey(
    request: Request,
    response: Response,
    settings: SettingsDep,
    signin: SigninState = Depends(get_signin_state),
) -> None:
    """3.11: the customer cannot use their passkey and signs in with the password instead.

    Only marks the attempt. After the password and the emailed code, `complete` then offers a
    new passkey (3.12) instead of starting the session. Nothing changes in Okta here, and the
    mark alone gives no access: the offer needs a fully verified sign-in.
    """
    txn = signin.transactions.get(request.cookies.get(_txn_cookie(settings)))
    if txn is None or txn.step is not Step.OKTA_IDX:
        logger.debug("okta_idx_lost_passkey_ignored", reason="no_attempt")
        return
    if not getattr(signin.gateway, "can_replace_passkey", False):
        # Not configured: the sign-in carries on without the offer.
        logger.debug("okta_idx_lost_passkey_ignored", reason="replacement_not_configured")
        return
    txn.lost_passkey = True
    audit("signin_passkey_lost", email_fp=email_fingerprint(txn.email))


@router.post(
    "/activation/start",
    response_model=OktaStartResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
@public
async def activation_start(
    request: Request,
    response: Response,
    settings: SettingsDep,
) -> OktaStartResponse:
    """Begin an invitee's attempt. No email exists yet (the link carries only a token)."""
    existing: SigninState | None = getattr(request.app.state, "signin", None)
    if existing is not None:
        existing.transactions.delete(request.cookies.get(_txn_cookie(settings)))
    _clear_txn_cookie(response, settings)

    signin = get_signin_state(request)
    state = secrets.token_urlsafe(32)
    ttl = signin.config.activation_ttl_seconds
    txn = SigninTransaction(
        email="",
        step=Step.OKTA_IDX_ACTIVATION,
        created_at=now(),
        gateway_state={_STATE_KEY: state},
        ttl_seconds=ttl,
    )
    txn_id = signin.transactions.create(txn)
    _set_txn_cookie(response, settings, txn_id, ttl)
    logger.info("okta_idx_activation_started", outcome="idx")
    return OktaStartResponse(step="idx", state=state)


@router.post(
    "/complete",
    response_model=SigninStepResponse,
    response_model_exclude_none=True,
    dependencies=csrf,
)
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
@public
async def complete(
    request: Request,
    response: Response,
    body: OktaCompleteRequest,
    settings: SettingsDep,
    store: StoreDep,
    client_factory: ClientFactoryDep,
    signin: SigninState = Depends(get_signin_state),
    config: SigninConfig = Depends(get_signin_config),
) -> SigninStepResponse:
    """Redeem the interaction code, verify the ID token and sign the user in.

    The attempt must exist (a missing or expired one is the failed screen, not a
    silent restart) and the verified token must be for the address it started with.
    """
    txn_id = request.cookies.get(_txn_cookie(settings))
    txn = signin.transactions.get(txn_id)
    if txn is None:
        # The user did everything right but the attempt is gone (expired, restarted
        # elsewhere, another instance): say so with a reference, create nothing.
        result = failed(
            response, settings, signin, txn_id, ValueError("no sign-in attempt"), "no_attempt"
        )
        logger.warning("okta_idx_failed", stage="no_attempt", reference=result.reference)
        return result
    activation = txn.step is Step.OKTA_IDX_ACTIVATION
    if txn.step is not Step.OKTA_IDX and not activation:
        # Another kind of attempt: report where we are, create nothing.
        return _current_step(txn)

    expected = str(txn.gateway_state.get(_STATE_KEY, ""))
    if not expected or not secrets.compare_digest(expected.encode(), body.state.encode()):
        # A response that did not come from this attempt: end it.
        audit(
            "signin_order_violation",
            email_fp=None if activation else email_fingerprint(txn.email),
        )
        logger.warning("okta_idx_failed", stage="state_mismatch", reference=None)
        signin.transactions.delete(txn_id)
        _clear_txn_cookie(response, settings)
        return _current_step(None)

    # An activation attempt has no address until the token names one.
    fingerprint = None if activation else email_fingerprint(txn.email)
    lost_passkey_offer = txn.lost_passkey and not activation
    # Reserve the attempt BEFORE awaiting Okta: a concurrent or repeated request on
    # this attempt finds nothing, so one attempt mints at most one session.
    signin.transactions.delete(txn_id)

    stage = "exchange"
    started = time.perf_counter()
    try:
        async with client_factory() as client:
            tokens = await exchange_interaction_code(
                client,
                settings,
                interaction_code=body.interaction_code,
                verifier=body.code_verifier,
            )
        duration_ms = round((time.perf_counter() - started) * 1000)
        logger.info("okta_idx_token_exchanged", duration_ms=duration_ms, outcome="ok")
        if not tokens.id_token:
            raise ValueError("token response has no id_token")
        stage = "id_token"
        # PyJWKClient does blocking network I/O for the key set; keep it off the loop.
        claims = await asyncio.to_thread(
            verify_oidc_token,
            tokens.id_token,
            jwks_url=settings.jwks_url,
            issuer=settings.issuer,
            audience=settings.client_id,  # an ID token's audience is the client id
        )
    except _COMPLETE_ERRORS as e:
        if stage == "exchange":
            logger.warning(
                "okta_idx_token_exchanged",
                duration_ms=round((time.perf_counter() - started) * 1000),
                outcome="error",
                error_type=type(e).__name__,
            )
        result = failed(response, settings, signin, txn_id, e, stage)
        logger.error(
            "okta_idx_failed",
            reference=result.reference,
            stage=stage,
            error_type=type(e).__name__,
            email_fingerprint=fingerprint,
        )
        return result

    ctx = auth_context_from_claims(claims)
    token_email = ctx.email.strip().lower()
    rejection = None
    if not ctx.user_id or not token_email:
        rejection = "bad_claims"
    elif not activation and token_email != txn.email:
        # Someone else's code (or a swapped verifier): not who this attempt started for.
        rejection = "identity_mismatch"
    else:
        # staff, or the database could not say who this is: refused either way, but the logged
        # stage says which, so an outage is not read as a staff problem
        rejection = await completion_refusal(config, token_email)
    if rejection is not None:
        result = failed(response, settings, signin, txn_id, ValueError(rejection), rejection)
        logger.error(
            "okta_idx_failed",
            reference=result.reference,
            stage=rejection,
            email_fingerprint=fingerprint,
        )
        return result

    if activation:
        fingerprint = email_fingerprint(token_email)
    idp_user_id = ctx.idp_user_id or ctx.user_id  # Okta uid, else sub
    identity = SignedInIdentity(
        sub=ctx.user_id,
        email=ctx.email,
        name=str(claims.get("name") or ""),
        groups=ctx.groups,
        org_id=ctx.org_id,
        idp_user_id=idp_user_id,
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        expires_in=tokens.expires_in,
    )
    if lost_passkey_offer:
        # The mark came from a public route: only a token that shows the password AND the emailed
        # code unlocks the replacement. Otherwise the sign-in finishes normally, without the offer.
        missing = missing_factors(claims)
        if missing:
            lost_passkey_offer = False
            audit("signin_passkey_replacement_refused", email_fp=fingerprint)
            logger.warning(
                "okta_idx_replacement_refused",
                reason="factors_missing",
                missing_factors=missing,
                idp_user_id=idp_user_id,
            )
    if lost_passkey_offer and not await onboard_users.may_offer_passkey_replacement(token_email):
        # Checked here, not only at the email step: that check is skipped in generic mode, lets
        # a lookup failure through, and ran up to a whole attempt ago.
        lost_passkey_offer = False
        audit("signin_passkey_replacement_refused", email_fp=fingerprint)
        logger.warning(
            "okta_idx_replacement_refused",
            reason="account_not_active",
            idp_user_id=idp_user_id,
        )
    if lost_passkey_offer:
        # Both factors passed after "can't use my passkey" (3.11): hold the identity and offer
        # a new passkey (3.12) in a new attempt. The session starts after it or "Not now".
        held = SigninTransaction(
            email=token_email,
            step=Step.REPLACE_PASSKEY,
            created_at=now(),
            held_identity=identity,
            gateway_state={"okta_user_id": idp_user_id, "email": token_email},
            lost_passkey=True,
            # Shorter than a whole attempt: the Okta tokens are held in memory until it ends.
            ttl_seconds=signin.config.replace_passkey_ttl_seconds,
        )
        held_id = signin.transactions.create(held)
        _set_txn_cookie(response, settings, held_id, signin.config.replace_passkey_ttl_seconds)
        audit("signin_passkey_replacement_offered", email_fp=fingerprint)
        logger.info("okta_idx_replacement_offered", idp_user_id=idp_user_id)
        return _step(SigninStep.REPLACE_PASSKEY, held)
    method = "okta_idx_activation" if activation else "okta_idx"
    if activation:
        # Sign-up is complete (Okta only returns the code once the sign-in method and the email
        # code are done): this attempt, state-bound and single use, is what turns the invited
        # user active. A normal sign-in never gets here (ADR-0006).
        try:
            await onboard_users.activate_on_signup(okta_user_id=idp_user_id, email=token_email)
        except SQLAlchemyError as e:
            result = failed(response, settings, signin, txn_id, e, "activation_failed")
            logger.error(
                "okta_idx_failed",
                reference=result.reference,
                stage="activation_failed",
                error_type=type(e).__name__,
                idp_user_id=idp_user_id,
                email_fingerprint=fingerprint,
            )
            return result
    try:
        await finish_signin(request, response, settings, store, signin, txn_id, identity, method)
    except SigninRefusedError as e:
        # A valid Okta sign-in the session backend will not accept (session-core: the
        # account is not active yet). No session; never activate here (ADR-0006).
        reason = str(e.__cause__) if e.__cause__ is not None else "unknown"
        result = failed(response, settings, signin, txn_id, e, "not_active")
        logger.error(
            "okta_idx_failed",
            reference=result.reference,
            stage="not_active",
            reason=reason,
            idp_user_id=idp_user_id,
            email_fingerprint=fingerprint,
        )
        return result
    logger.info("okta_idx_completed", idp_user_id=idp_user_id, email_fingerprint=fingerprint)
    if activation:
        return _step(SigninStep.ACCOUNT_READY, redirect_to=settings.post_login_path)
    return _step(SigninStep.DONE, redirect_to=settings.post_login_path)


def build_okta_js_router() -> APIRouter:
    return router
