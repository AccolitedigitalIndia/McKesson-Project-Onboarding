"""TEMPORARY: two guarded demo routes that prove the service-side route guard end to end.

Removed in a follow-up PR, together with the `enable_guard_demo` setting and the lines in
`main.py` marked TEMPORARY. That PR registers `ServiceGuard` on the whole app, gives every route a
real `@requires`/`@public`, and calls `assert_guarded(app)`. Until then the guard is a dependency of
this router only, so every other route behaves exactly as before (and `assert_guarded`, which needs
the guard app-wide, is not called).

The routes return ids and permission codes only: never a token, an email or a name.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI
from session_core.guard import (
    Caller,
    DbLookup,
    Lookup,
    ServiceGuard,
    get_caller,
    requires,
)
from session_core.policy import SessionPolicy
from session_core.tokens import ServiceTokenVerifier

from app.config import Settings

# Who may call this service, and who the token is for. The BFF mints tokens with the same values.
SERVICE_TOKEN_ISSUER = "bff-customer"
SERVICE_TOKEN_AUDIENCE = "user-service"


def build_demo_router(app: FastAPI, settings: Settings) -> APIRouter:
    if not settings.service_token_public_keys:
        raise RuntimeError("the guard demo needs service_token_public_keys")
    verifier = ServiceTokenVerifier(
        settings.service_token_public_keys, SERVICE_TOKEN_ISSUER, SERVICE_TOKEN_AUDIENCE
    )

    @asynccontextmanager
    async def lookup() -> AsyncIterator[Lookup]:
        # The session factory exists only once the app has started, so it is read per call.
        async with app.state.session_factory() as db:
            yield DbLookup(db)

    guard = ServiceGuard(verifier, lookup, SessionPolicy.from_env())
    router = APIRouter(prefix="/demo", tags=["demo (temporary)"], dependencies=[Depends(guard)])

    def describe(caller: Caller) -> dict[str, object]:
        return {
            "user_uid": str(caller.user_uid),
            "session_uid": str(caller.session_uid),
            "user_type": caller.user_type,
            "tenant_uids": sorted(str(t) for t in caller.tenant_uids),
            "permissions": sorted(caller.permissions),
        }

    @router.get("/whoami")
    @requires("case.view")
    async def whoami(caller: Annotated[Caller, Depends(get_caller)]) -> dict[str, object]:
        return describe(caller)

    @router.get("/admin-only")
    @requires("user.manage")
    async def admin_only(caller: Annotated[Caller, Depends(get_caller)]) -> dict[str, object]:
        return describe(caller)

    return router
