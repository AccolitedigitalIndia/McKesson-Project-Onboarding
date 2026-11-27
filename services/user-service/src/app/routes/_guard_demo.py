"""TEMPORARY: two demo routes that show a user's permission being enforced end to end.

They are the only routes here that are called for a signed-in user (with the short-lived token a BFF
mints per call) rather than by a trusted service, so the BFF's own demo calls them. They are guarded
by the same app-wide guard as every other route (``app.guard``); they carry no guard of their own.

Removed together with the BFF's demo route, the `enable_guard_demo` setting and the lines in
`main.py` marked TEMPORARY, once a real route is called for a user.

The routes return ids and permission codes only: never a token, an email or a name.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI
from session_core.guard import Caller, get_caller, requires

from app.config import Settings
from app.guard import SERVICE_TOKEN_AUDIENCE, SERVICE_TOKEN_ISSUER

__all__ = ["SERVICE_TOKEN_AUDIENCE", "SERVICE_TOKEN_ISSUER", "build_demo_router"]


def build_demo_router(app: FastAPI, settings: Settings) -> APIRouter:
    if not settings.service_token_public_keys:
        raise RuntimeError("the guard demo needs service_token_public_keys")
    router = APIRouter(prefix="/demo", tags=["demo (temporary)"])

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
