"""Okta login router (mounted at /auth): login, callback, logout, me."""

from __future__ import annotations

import asyncio
import re
import secrets
from collections.abc import Callable
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from jwt.exceptions import InvalidTokenError, PyJWKClientError

from auth_core.log import get_logger
from auth_core.oidc import auth_context_from_claims, verify_oidc_token
from auth_core.session_login.backend import LoginRefused, SessionBackend
from auth_core.session_login.cookies import (
    clear_login_binding_cookie,
    clear_session_cookie,
    login_binding_cookie_name,
    set_login_binding_cookie,
    set_session_cookie,
)
from auth_core.session_login.deps import (
    BackendDep,
    ClientFactoryDep,
    CurrentAuth,
    SettingsDep,
    StoreDep,
    require_same_origin,
)
from auth_core.session_login.dpop import generate_key
from auth_core.session_login.oidc_client import (
    TokenError,
    build_authorize_url,
    exchange_code,
    new_pkce_pair,
)
from auth_core.session_login.reference import new_reference
from auth_core.session_login.sessions import PendingLogin, SessionStore, now
from auth_core.session_login.settings import Settings

logger = get_logger(__name__)

# OAuth 2.0 / OIDC error codes an IdP may send back; anything else is logged
# as "other" so an attacker cannot write arbitrary text into the logs.
_KNOWN_IDP_ERRORS = frozenset(
    {
        "access_denied",
        "invalid_request",
        "unauthorized_client",
        "unsupported_response_type",
        "invalid_scope",
        "server_error",
        "temporarily_unavailable",
        "login_required",
        "consent_required",
        "interaction_required",
        "account_selection_required",
    }
)

# A plausible email for login_hint; anything else is dropped, not forwarded.
_LOGIN_HINT = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s]{1,63}$")


def _failure_redirect(settings: Settings, reason: str, **log: object) -> RedirectResponse:
    """Send the browser to the sign-in failure screen with a support reference.

    The browser never sees the technical reason; it is logged against the
    reference so support can find it.
    """
    reference = new_reference()
    logger.warning("login_failed", reason=reason, reference=reference, **log)
    sep = "&" if "?" in settings.failure_url else "?"
    return RedirectResponse(
        f"{settings.failure_url}{sep}{urlencode({'ref': reference})}", status_code=302
    )


# What the database session backend says when a sign-in is refused for want of any permission.
_NO_ROLE = "no_role"


def build_auth_router(
    login_event: str = "login", *, role_pending_redirect: bool = False
) -> APIRouter:
    """Routes under /auth. `login_event` names the log line written on a successful login.

    `role_pending_redirect` (the staff BFF): a sign-in refused because the person holds no role yet
    creates no session and sends the browser to the "role being set up" page
    (`Settings.pending_url`) instead of the failure screen. Any other refusal keeps the generic
    failure screen and its support reference."""
    auth_router = APIRouter(prefix="/auth", tags=["auth"])

    @auth_router.get("/login")
    async def login(
        settings: SettingsDep, store: StoreDep, login_hint: str | None = None
    ) -> RedirectResponse:
        if settings.is_mock:
            # The mock gateway has no hosted login page; the app's own sign-in
            # screens are the only way in.
            raise HTTPException(status_code=404, detail="Not Found")
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier, challenge = new_pkce_pair()
        store.put_pending(state, PendingLogin(nonce=nonce, verifier=verifier, created_at=now()))
        hint = login_hint.strip() if login_hint else ""
        url = build_authorize_url(
            settings,
            state=state,
            nonce=nonce,
            challenge=challenge,
            login_hint=hint if hint and len(hint) <= 254 and _LOGIN_HINT.match(hint) else None,
        )
        response = RedirectResponse(url, status_code=302)
        set_login_binding_cookie(response, settings, state)
        return response

    @auth_router.get("/callback")
    async def callback(
        request: Request,
        settings: SettingsDep,
        store: StoreDep,
        backend: BackendDep,
        client_factory: ClientFactoryDep,
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
    ) -> RedirectResponse:
        if settings.is_mock:
            raise HTTPException(status_code=404, detail="Not Found")
        # The binding cookie is single use: every callback answer clears it.
        response = await _complete_callback(
            request, settings, store, backend, client_factory, code=code, state=state, error=error
        )
        clear_login_binding_cookie(response, settings)
        return response

    async def _complete_callback(
        request: Request,
        settings: Settings,
        store: SessionStore,
        backend: SessionBackend,
        client_factory: Callable[[], httpx.AsyncClient],
        *,
        code: str | None,
        state: str | None,
        error: str | None,
    ) -> RedirectResponse:
        if error:
            if state:
                store.pop_pending(state)  # this attempt is over
            idp_error = error if error in _KNOWN_IDP_ERRORS else "other"
            return _failure_redirect(settings, "denied_by_idp", idp_error=idp_error)
        if not code or not state:
            return _failure_redirect(settings, "missing_code_or_state")

        pending = store.pop_pending(state)
        if pending is None:
            return _failure_redirect(settings, "unknown_or_expired_state")
        # Login CSRF: the callback must come back to the browser that started
        # the login. A forwarded callback URL arrives without the cookie.
        binding = request.cookies.get(login_binding_cookie_name(settings), "")
        if not secrets.compare_digest(binding.encode(), state.encode()):
            return _failure_redirect(settings, "login_started_in_another_browser")

        dpop_key = generate_key() if settings.dpop_enabled else None
        try:
            async with client_factory() as client:
                tokens = await exchange_code(
                    client, settings, code=code, verifier=pending.verifier, dpop_key=dpop_key
                )
        except TokenError as e:
            # Only the type: provider responses can carry request details.
            return _failure_redirect(settings, "code_exchange_failed", error_type=type(e).__name__)

        if not tokens.id_token:
            return _failure_redirect(settings, "no_id_token")

        try:
            # PyJWKClient does blocking network I/O for the key set; keep it off the loop.
            claims = await asyncio.to_thread(
                verify_oidc_token,
                tokens.id_token,
                jwks_url=settings.jwks_url,
                issuer=settings.issuer,
                audience=settings.client_id,  # an ID token's audience is the client id
                nonce=pending.nonce,
            )
        except (InvalidTokenError, PyJWKClientError, OSError, ValueError) as e:
            return _failure_redirect(settings, "id_token_rejected", error_type=type(e).__name__)

        ctx = auth_context_from_claims(claims)
        # Role/function mapping is owned elsewhere and deferred: for now just record
        # which groups Okta sent so the mapping can be built against real data.
        logger.info(
            login_event,
            sub=ctx.user_id,
            email=ctx.email,
            groups=ctx.groups,
            refresh_token_issued=tokens.refresh_token is not None,
        )

        try:
            session_id = await backend.login(claims, tokens, dpop_key=dpop_key)
        except LoginRefused as e:
            if role_pending_redirect and str(e) == _NO_ROLE:
                # No session was created: the page only tells them what happens next.
                logger.info("login_role_pending")
                return RedirectResponse(settings.pending_url, status_code=302)
            # The backend logged why; the browser only gets the failure screen and a reference.
            return _failure_redirect(settings, "login_refused", refusal=str(e))

        response = RedirectResponse(settings.post_login_url, status_code=302)
        set_session_cookie(response, settings, session_id, max_age=backend.cookie_max_age())
        return response

    @auth_router.post("/logout", status_code=204, dependencies=[Depends(require_same_origin)])
    async def logout(request: Request, settings: SettingsDep, backend: BackendDep) -> Response:
        session_id = request.cookies.get(settings.cookie_name)
        if session_id:
            try:
                await backend.logout(session_id)
            except HTTPException as e:
                # The store was unavailable: say so (503), but still drop the cookie so the
                # browser is signed out; the server-side session ends on its own timeouts.
                failed = JSONResponse(status_code=e.status_code, content={"detail": e.detail})
                clear_session_cookie(failed, settings)
                return failed
        response = Response(status_code=204)
        clear_session_cookie(response, settings)
        return response

    @auth_router.get("/session")
    async def session_info(
        request: Request, settings: SettingsDep, backend: BackendDep
    ) -> dict[str, int]:
        """Time left before the session times out. Reading it is not activity."""
        cookie = request.cookies.get(settings.cookie_name)
        if not cookie:
            raise HTTPException(status_code=401, detail="Not authenticated")
        return await backend.session_status(cookie, extend=False)

    @auth_router.post("/session/extend", dependencies=[Depends(require_same_origin)])
    async def extend_session(
        request: Request, settings: SettingsDep, backend: BackendDep
    ) -> dict[str, int]:
        """'Stay logged in': counts as activity, so the idle timer restarts."""
        cookie = request.cookies.get(settings.cookie_name)
        if not cookie:
            raise HTTPException(status_code=401, detail="Not authenticated")
        return await backend.session_status(cookie, extend=True)

    @auth_router.get("/me")
    async def me(user: CurrentAuth) -> dict[str, object]:
        return {
            "sub": user.user_id,
            "email": user.email,
            "name": user.name,
            "groups": user.groups,
        }

    return auth_router
