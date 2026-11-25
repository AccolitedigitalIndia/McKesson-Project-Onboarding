"""The original session backend: sessions in process memory, Okta tokens kept in the session."""

from __future__ import annotations

from collections.abc import Callable

import httpx
from fastapi import HTTPException

from auth_core.oidc import AuthContext, auth_context_from_claims
from auth_core.session_login.deps import (
    auth_context_from_session,
    peek_session_by_id,
    resolve_session_by_id,
    session_status,
)
from auth_core.session_login.dpop import DPoPKey
from auth_core.session_login.oidc_client import TokenSet, revoke_token
from auth_core.session_login.sessions import Session, SessionStore, now
from auth_core.session_login.settings import Settings


class InMemoryBackend:
    """Sessions in process memory, with the Okta tokens kept in the session."""

    def __init__(
        self,
        store: SessionStore,
        settings_provider: Callable[[], Settings],
        client_factory: Callable[[], httpx.AsyncClient],
    ) -> None:
        self._store = store
        self._settings = settings_provider
        self._client_factory = client_factory

    def cookie_max_age(self) -> int:
        return self._settings().session_absolute_seconds

    async def login(
        self,
        claims: dict[str, object],
        tokens: TokenSet,
        *,
        dpop_key: DPoPKey | None = None,
    ) -> str:
        ctx = auth_context_from_claims(claims)
        t = now()
        return self._store.create(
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
                name=str(claims.get("name") or ""),
            )
        )

    async def authenticate(self, cookie: str) -> AuthContext:
        session = await resolve_session_by_id(
            cookie, self._settings(), self._store, self._client_factory
        )
        return auth_context_from_session(session)

    async def logout(self, cookie: str) -> None:
        session = self._store.get(cookie)
        self._store.delete(cookie)
        if session is None:
            return
        settings = self._settings()
        if settings.is_mock:
            return  # a mock-gateway session holds no real Okta token: nothing to revoke
        async with self._client_factory() as client:
            if session.refresh_token:
                await revoke_token(
                    client, settings, token=session.refresh_token, hint="refresh_token"
                )
            await revoke_token(client, settings, token=session.access_token, hint="access_token")

    async def session_status(self, cookie: str, *, extend: bool) -> dict[str, int]:
        settings = self._settings()
        if extend:
            session = await resolve_session_by_id(
                cookie, settings, self._store, self._client_factory
            )
        else:
            peeked = peek_session_by_id(cookie, settings, self._store)
            if peeked is None:
                raise HTTPException(status_code=401, detail="Not authenticated")
            session = peeked
        return session_status(session, settings)
