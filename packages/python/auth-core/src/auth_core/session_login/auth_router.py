"""Okta login router (mounted at /auth): login, callback, logout, me."""

from __future__ import annotations

import asyncio
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from jwt.exceptions import InvalidTokenError, PyJWKClientError

from auth_core.log import get_logger
from auth_core.oidc import auth_context_from_claims, verify_oidc_token
from auth_core.session_login.deps import (
    ClientFactoryDep,
    CurrentSession,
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
    revoke_token,
)
from auth_core.session_login.sessions import PendingLogin, Session, now

logger = get_logger(__name__)


def build_auth_router(login_event: str = "login") -> APIRouter:
    """Routes under /auth. `login_event` names the log line written on a successful login."""
    auth_router = APIRouter(prefix="/auth", tags=["auth"])

    @auth_router.get("/login")
    async def login(
        settings: SettingsDep, store: StoreDep, login_hint: str | None = None
    ) -> RedirectResponse:
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier, challenge = new_pkce_pair()
        store.put_pending(state, PendingLogin(nonce=nonce, verifier=verifier, created_at=now()))
        url = build_authorize_url(
            settings, state=state, nonce=nonce, challenge=challenge, login_hint=login_hint
        )
        return RedirectResponse(url, status_code=302)

    @auth_router.get("/callback")
    async def callback(
        settings: SettingsDep,
        store: StoreDep,
        client_factory: ClientFactoryDep,
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
    ) -> RedirectResponse:
        if error:
            logger.warning("login_denied_by_idp", error=error)
            raise HTTPException(status_code=400, detail="Login was not completed")
        if not code or not state:
            raise HTTPException(status_code=400, detail="Missing code or state")

        pending = store.pop_pending(state)
        if pending is None:
            raise HTTPException(status_code=400, detail="Unknown or expired login attempt")

        dpop_key = generate_key() if settings.dpop_enabled else None
        try:
            async with client_factory() as client:
                tokens = await exchange_code(
                    client, settings, code=code, verifier=pending.verifier, dpop_key=dpop_key
                )
        except TokenError as e:
            logger.warning(
                "code_exchange_failed",
                error=str(e),
                status_code=e.status_code,
                oauth_error=e.oauth_error,
                oauth_error_description=e.oauth_error_description,
            )
            raise HTTPException(status_code=401, detail="Login failed") from e

        if not tokens.id_token:
            raise HTTPException(status_code=401, detail="Login failed")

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
            logger.warning("id_token_rejected", error=str(e))
            raise HTTPException(status_code=401, detail="Login failed") from e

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
        response.set_cookie(
            settings.cookie_name,
            session_id,
            max_age=settings.session_absolute_seconds,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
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
        if session is not None:
            async with client_factory() as client:
                if session.refresh_token:
                    await revoke_token(
                        client, settings, token=session.refresh_token, hint="refresh_token"
                    )
                await revoke_token(
                    client, settings, token=session.access_token, hint="access_token"
                )
        response = Response(status_code=204)
        response.delete_cookie(settings.cookie_name, path="/")
        return response

    @auth_router.get("/me")
    async def me(session: CurrentSession) -> dict[str, object]:
        return {
            "sub": session.sub,
            "email": session.email,
            "name": session.name,
            "groups": session.groups,
        }

    return auth_router
