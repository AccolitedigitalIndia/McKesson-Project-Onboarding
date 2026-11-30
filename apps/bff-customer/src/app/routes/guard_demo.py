"""TEMPORARY: forward a signed-in user's request to the user-service guard demo routes.

Removed in a follow-up PR together with `services/user-service/src/app/routes/_guard_demo.py`.
Mounted only when ENABLE_GUARD_DEMO=true, and only useful with SESSION_BACKEND=db (the in-memory
backend has no service tokens, so these routes answer 404 there).
"""

from __future__ import annotations

from typing import Any

from app.service_calls import USER_SERVICE_AUDIENCE, call_service, user_service_url
from authz_core import public
from fastapi import APIRouter, HTTPException, Request, Response

router = APIRouter(prefix="/demo", tags=["demo (temporary)"])


async def _forward(request: Request, path: str) -> Response:
    state = request.app.state.session_login
    backend: Any = state.backend
    mint = getattr(backend, "service_token_for", None)
    if mint is None or state.settings is None:
        raise HTTPException(status_code=404, detail="Not Found")
    cookie = request.cookies.get(state.settings.cookie_name)
    if not cookie:
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = await mint(cookie, USER_SERVICE_AUDIENCE)
    upstream = await call_service(token, "GET", f"{user_service_url()}{path}")
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
    )


@router.get("/whoami")
@public
async def whoami(request: Request) -> Response:
    return await _forward(request, "/demo/whoami")


@router.get("/admin-only")
@public
async def admin_only(request: Request) -> Response:
    return await _forward(request, "/demo/admin-only")
