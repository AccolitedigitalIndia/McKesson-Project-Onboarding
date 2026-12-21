"""Role administration for staff: a gated pass-through to the internal user-service.

An admin manages roles (``/api/admin/access/auth-groups``), permissions
(``/api/admin/access/auth-permissions``) and who holds which role
(``/api/admin/access/user-groups``, ``/api/admin/access/users/{uid}/access``), and lists staff
(``/api/admin/access/users``) to pick from. The user-service has no sign-in of its own, so this is
where access is checked: only staff holding ``roles.manage`` get through, state-changing calls
must come from the web app's origin, and the acting staff member's
uid is sent to the service for ``created_by`` / ``updated_by`` (a client-sent ``x-actor-uid`` is
never forwarded).

``USER_SERVICE_URL`` is the service's base URL, for example ``http://user-service:8000``.
``USER_SERVICE_TOKEN`` is this service's own key (sent as ``X-Service-Token``); it must equal the
"bff-internal" entry of the user-service's ``USER_SERVICE_TOKENS``, and opens only the role and
access routes.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import AsyncIterator
from typing import Annotated

import httpx
from authz_core import Caller, get_caller, requires
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from mckesson_logging import get_logger

log = get_logger(__name__)

ADMIN_PERMISSION = "roles.manage"
_RESOURCES = {"auth-groups", "auth-permissions", "user-groups"}
_SEGMENT = re.compile(
    r"[A-Za-z0-9-]+"
)  # a resource name or a uuid: nothing that can climb or inject
_UUID = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
# Only the staff list (GET users) takes a search text or a status; nothing else filters on them.
_USERS_ONLY_PARAMS = {"q", "status"}
_QUERY_PARAMS = {
    *_USERS_ONLY_PARAMS,
    "is_active",
    "limit",
    "offset",
    "user_uid",
    "group_uid",
    "tenant_uid",
}
_FORWARDED_RESPONSE_HEADERS = ("content-type", "location")

# CSRF (Origin on unsafe methods) is checked for every non-public route by the staff resolver.
# Under /api so the staff ingress and the Vite dev proxy carry it; the sub-prefix keeps this
# catch-all away from the fixed /api/admin/* routes (settings, password-users import).
PREFIX = "/api/admin/access"
router = APIRouter(prefix=PREFIX, tags=["admin"])


def user_service_token() -> str | None:
    return (os.getenv("USER_SERVICE_TOKEN") or "").strip() or None


def user_service_url() -> str | None:
    return (os.getenv("USER_SERVICE_URL") or "").strip().rstrip("/") or None


async def get_user_service_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        yield client


Admin = Annotated[Caller, Depends(get_caller)]
Client = Annotated[httpx.AsyncClient, Depends(get_user_service_client)]


def _allowed(path: str, method: str = "GET") -> bool:
    """Only the role resources, the staff list (``GET users``), ``users/<uuid>/access``, and a
    user's tenant memberships:
    ``POST users/<uuid>/tenants`` adds one and ``DELETE users/<uuid>/tenants/<uuid>`` removes one.
    Everyone who reaches this proxy holds ``roles.manage``, so only an administrator can add a
    user to a tenant, the super tenant (McKesson) included.

    Every segment must be plain letters, digits and hyphens, so ``..``, ``.``, empty segments and
    anything that could add a query or fragment (the path arrives already decoded) are refused:
    ``auth-groups/../users/x`` must never reach the service's other routes.
    """
    segments = path.split("/")
    if not all(_SEGMENT.fullmatch(segment) for segment in segments):
        return False
    if segments == ["users"]:
        return method == "GET"
    if segments[0] in _RESOURCES:
        return True
    if segments[0] != "users" or len(segments) < 3 or not _UUID.fullmatch(segments[1]):
        return False
    if len(segments) == 3 and segments[2] == "access":
        # the user-service answers empty roles and permissions for a user who is not an active
        # internal user (pending, disabled or a customer contact)
        return True
    if len(segments) == 3 and segments[2] == "tenants":
        return method == "POST"
    return (
        len(segments) == 4
        and segments[2] == "tenants"
        and bool(_UUID.fullmatch(segments[3]))
        and method == "DELETE"
    )


@router.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@requires(ADMIN_PERMISSION)
async def forward(path: str, request: Request, admin: Admin, client: Client) -> Response:
    if not _allowed(path, request.method):
        raise HTTPException(status_code=404, detail="Not found")
    sent = set(request.query_params)
    if not sent <= _QUERY_PARAMS or (path != "users" and sent & _USERS_ONLY_PARAMS):
        raise HTTPException(status_code=422, detail="Unknown query parameter")
    # multi_items keeps a repeated parameter (``user_uid=a&user_uid=b``); a mapping keeps the last.
    params = httpx.QueryParams(request.query_params.multi_items())
    if path == "users":  # the staff list: whatever is asked, it holds internal users only
        params = params.set("user_type", "internal")
    base = user_service_url()
    token = user_service_token()
    if base is None or token is None:
        log.error(
            "user_service_not_configured", url_set=base is not None, token_set=token is not None
        )
        raise HTTPException(status_code=503, detail="The role service is not configured")

    headers = {"x-actor-uid": str(admin.user_uid), "x-service-token": token}
    if request.headers.get("content-type"):
        headers["content-type"] = request.headers["content-type"]
    started = time.perf_counter()
    try:
        upstream = await client.request(
            request.method,
            f"{base}/{path}",
            params=params,
            content=await request.body(),
            headers=headers,
        )
    except httpx.HTTPError as exc:
        log.error(
            "user_service_call_failed",
            method=request.method,
            resource=path.split("/", 1)[0],
            error_type=type(exc).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        raise HTTPException(status_code=502, detail="The role service is not reachable") from None
    log.info(
        "user_service_called",
        method=request.method,
        resource=path.split("/", 1)[0],
        status=upstream.status_code,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )

    out = Response(content=upstream.content, status_code=upstream.status_code)
    for name in _FORWARDED_RESPONSE_HEADERS:
        value = upstream.headers.get(name)
        if value is None:
            continue
        if name == "location":
            if not value.startswith("/") or value.startswith("//"):
                continue  # only a path on the service itself is passed on
            value = f"{PREFIX}{value}"
        out.headers[name] = value
    return out
