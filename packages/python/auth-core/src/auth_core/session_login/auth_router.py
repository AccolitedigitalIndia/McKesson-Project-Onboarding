"""Okta login router (mounted at /auth): login, callback, logout, me."""

from __future__ import annotations

import asyncio
import re
import secrets
from collections.abc import Callable
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from jwt.exceptions import InvalidTokenError, PyJWKClientError

from auth_core.log import get_logger
from auth_core.oidc import auth_context_from_claims, verify_oidc_token
from auth_core.session_login.cookies import (
    clear_login_binding_cookie,
    clear_session_cookie,
    login_binding_cookie_name,
    set_login_binding_cookie,
    set_session_cookie,
)
from auth_core.session_login.deps import (
    ClientFactoryDep,
    CurrentSession,
    SettingsDep,
    StoreDep,
    peek_session,
    require_same_origin,
    session_status,
)
from auth_core.session_login.dpop import generate_key
from auth_core.session_login.oidc_client import (
    TokenError,
    build_authorize_url,
    exchange_code,
    new_pkce_pair,
    revoke_token,
)
from auth_core.session_login.reference import new_reference
from auth_core.session_login.sessions import PendingLogin, Session, SessionStore, now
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


def build_auth_router(login_event: str = "login") -> APIRouter:
    """Routes under /auth. `login_event` names the log line written on a successful login."""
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
        client_factory: ClientFactoryDep,
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
    ) -> RedirectResponse:
        if settings.is_mock:
            raise HTTPException(status_code=404, detail="Not Found")
        # The binding cookie is single use: every callback answer clears it.
        response = await _complete_callback(
            request, settings, store, client_factory, code=code, state=state, error=error
        )
        clear_login_binding_cookie(response, settings)
        return response

    async def _complete_callback(
        request: Request,
        settings: Settings,
        store: SessionStore,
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
        name = str(claims.get("name") or "")
        # Role/function mapping is owned elsewhere and deferred: for now just record
        # which groups Okta sent so the mapping can be built against real data.
        logger.info(
            login_event,
            sub=ctx.user_id,
            email=ctx.email,
            groups=ctx.groups,
            refresh_token_issued=tokens.refresh_token is not None,
        )

        t = now()
        session_id = store.create(
            Session(
                sub=ctx.user_id,
                email=ctx.email,
                groups=ctx.groups,
                access_token=tokens.access_token,
                refresh_token=tokens.refresh_token,
                access_expires_at=t + tokens.expires_in,
                created_at=t,
                last_seen_at=t,
                dpop_key=dpop_key,
                org_id=ctx.org_id,
                idp_user_id=ctx.idp_user_id,
                name=name,
            )
        )
        response = RedirectResponse(settings.post_login_url, status_code=302)
        set_session_cookie(response, settings, session_id)
        return response

    @auth_router.post("/logout", status_code=204, dependencies=[Depends(require_same_origin)])
    async def logout(
        request: Request,
        settings: SettingsDep,
        store: StoreDep,
        client_factory: ClientFactoryDep,
    ) -> Response:
        session_id = request.cookies.get(settings.cookie_name)
        session = store.get(session_id) if session_id else None
        if session_id:
            store.delete(session_id)
        if session is not None and not settings.is_mock:
            async with client_factory() as client:
                if session.refresh_token:
                    await revoke_token(
                        client, settings, token=session.refresh_token, hint="refresh_token"
                    )
                await revoke_token(
                    client, settings, token=session.access_token, hint="access_token"
                )
        response = Response(status_code=204)
        clear_session_cookie(response, settings)
        return response

    @auth_router.get("/session")
    async def session_info(
        request: Request, settings: SettingsDep, store: StoreDep
    ) -> dict[str, int]:
        """Time left before the session times out. Reading it is not activity."""
        session = peek_session(request, settings, store)
        if session is None:
            raise HTTPException(status_code=401, detail="Not authenticated")
        return session_status(session, settings)

    @auth_router.post("/session/extend", dependencies=[Depends(require_same_origin)])
    async def extend_session(session: CurrentSession, settings: SettingsDep) -> dict[str, int]:
        """'Stay signed in': counts as activity, so the idle timer restarts."""
        return session_status(session, settings)

    @auth_router.get("/me")
    async def me(session: CurrentSession) -> dict[str, object]:
        return {
            "sub": session.sub,
            "email": session.email,
            "name": session.name,
            "groups": session.groups,
        }

    return auth_router
