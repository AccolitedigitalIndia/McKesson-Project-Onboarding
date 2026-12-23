"""The onboarding settings for staff (MPL-1081 / MPL-1082): a gated pass-through to the case
service,
which owns the settings (the requirements of an onboarding case).

Only a configurator (``configurator.access``, read from the database on every call by the shared
interceptor, ADR-0007) gets through. This service is where the person is checked:

* **Who acted**: the signed-in person's uid goes to the case service as ``X-Actor-Uid`` (it checks
  the permission again from the database and records them as the author); whatever the browser sent
  is replaced. The case service believes it only because the call carries this service's own key.
* **Only the routes below** are reachable, each with its own method and path (no catch-all), and
  only the query parameters the case service reads. Browser headers are never forwarded.
* State-changing calls must come from the web app's origin (checked for every non-public route by
  the staff resolver).

``CASE_SERVICE_URL`` is the case service's base URL (for example ``http://case-service:8006``).
``CASE_SERVICE_TOKEN`` is this service's own key (the ``bff-internal`` entry of the case service's
``CASE_SERVICE_TOKENS``), sent as ``X-Service-Token``; unset means 503.
Nothing here logs a body: only the route name, the method, the status, the duration and ids.
"""

from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator
from typing import Annotated, Literal

import httpx
from app.deps import Staff
from authz_core import requires
from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from mckesson_logging import get_logger

log = get_logger(__name__)

ACTOR_HEADER = "X-Actor-Uid"
PERMISSION = "configurator.access"
# The only query parameters the case service reads (anything else is refused, not forwarded).
_QUERY = {"base_version_no", "limit", "offset", "include"}
_FORWARDED_RESPONSE_HEADERS = ("content-type",)
_KEY = r"^[a-z0-9_]{1,60}$"

# Under /api so the staff ingress and the Vite dev proxy carry it.
router = APIRouter(prefix="/api/onboarding-settings", tags=["onboarding-settings"])


def case_service_url() -> str | None:
    return (os.getenv("CASE_SERVICE_URL") or "").strip().rstrip("/") or None


def case_service_token() -> str | None:
    return (os.getenv("CASE_SERVICE_TOKEN") or "").strip() or None


async def get_case_service_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        yield client


Client = Annotated[httpx.AsyncClient, Depends(get_case_service_client)]


# The ``detail`` of the case service's 403 for a person who lacks the permission
# (``services/mckesson-onboard-case-service/src/app/deps.py``). The interceptor's refusal of the
# calling service's key answers ``Forbidden`` with the same envelope and no code of its own.
ACTOR_NOT_PERMITTED = "actor_not_permitted"


def _is_a_key_refusal(upstream: httpx.Response) -> bool:
    """A 401, or a 403 that is not the person's: the key, not the person. This service has checked
    the person (``@requires``), so the case service refusing with anything but
    ``actor_not_permitted`` means it refused THIS service's key. A 403 for the person's permission
    is passed on."""
    if upstream.status_code == 401:
        return True
    if upstream.status_code != 403:
        return False
    try:
        body = upstream.json()
    except ValueError:
        return True
    return not (isinstance(body, dict) and body.get("detail") == ACTOR_NOT_PERMITTED)


async def _call(
    client: httpx.AsyncClient,
    staff: Staff,
    request: Request,
    path: str,
    *,
    route: str,
    body: bool = False,
) -> Response:
    base, token = case_service_url(), case_service_token()
    if base is None or token is None:
        log.error(
            "case_service_not_configured", url_set=base is not None, token_set=token is not None
        )
        raise HTTPException(status_code=503, detail="The settings service is not configured")
    if not set(request.query_params) <= _QUERY:
        raise HTTPException(status_code=422, detail="Unknown query parameter")
    headers = {"x-service-token": token, ACTOR_HEADER: str(staff.user_uid)}
    content: bytes | None = None
    if body:
        content = await request.body()
        headers["content-type"] = request.headers.get("content-type", "application/json")
    started = time.perf_counter()
    try:
        upstream = await client.request(
            request.method,
            f"{base}/onboarding-settings{path}",
            params=dict(request.query_params),  # only the names in _QUERY, one value each
            content=content,
            headers=headers,
        )
    except httpx.HTTPError as exc:
        log.error(
            "case_service_call_failed",
            route=route,
            method=request.method,
            error_type=type(exc).__name__,
            user_id=str(staff.user_uid),
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        raise HTTPException(
            status_code=502, detail="The settings service is not reachable"
        ) from None
    log.info(
        "case_service_called",
        route=route,
        method=request.method,
        status=upstream.status_code,
        user_id=str(staff.user_uid),
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    if _is_a_key_refusal(upstream):
        # the person is signed in and allowed (this BFF checked): the settings service refused THIS
        # service's key. That is a configuration fault, not the person's sign-in or permission, so
        # it must not reach the browser as a 401 or 403 (the app would send them to sign in or to
        # the access-denied page).
        log.error(
            "case_service_refused_the_key",
            route=route,
            status=upstream.status_code,
            user_id=str(staff.user_uid),
        )
        raise HTTPException(status_code=502, detail="The settings service refused this request")
    out = Response(content=upstream.content, status_code=upstream.status_code)
    for name in _FORWARDED_RESPONSE_HEADERS:
        if (value := upstream.headers.get(name)) is not None:
            out.headers[name] = value
    return out


@router.get("")
@requires(PERMISSION)
async def overview(request: Request, staff: Staff, client: Client) -> Response:
    """Everything the onboarding settings can change, in one read."""
    return await _call(client, staff, request, "", route="onboarding_settings.overview")


@router.get("/current")
@requires(PERMISSION)
async def current(request: Request, staff: Staff, client: Client) -> Response:
    return await _call(client, staff, request, "/current", route="onboarding_settings.current")


@router.get("/history")
@requires(PERMISSION)
async def history(request: Request, staff: Staff, client: Client) -> Response:
    return await _call(client, staff, request, "/history", route="onboarding_settings.history")


@router.get("/versions/{version_no}")
@requires(PERMISSION)
async def version(version_no: int, request: Request, staff: Staff, client: Client) -> Response:
    return await _call(
        client, staff, request, f"/versions/{version_no}", route="onboarding_settings.version"
    )


@router.put("")
@requires(PERMISSION)
async def replace(request: Request, staff: Staff, client: Client) -> Response:
    """Replace the document: a new version, or a held one after the freeze date (202)."""
    return await _call(client, staff, request, "", route="onboarding_settings.replace", body=True)


@router.patch("")
@requires(PERMISSION)
async def change(request: Request, staff: Staff, client: Client) -> Response:
    return await _call(client, staff, request, "", route="onboarding_settings.change", body=True)


@router.post("/held/{version_no}/release")
@requires(PERMISSION)
async def release(version_no: int, request: Request, staff: Staff, client: Client) -> Response:
    """Make a held version current (a different person than its author: 409 otherwise)."""
    return await _call(
        client, staff, request, f"/held/{version_no}/release", route="onboarding_settings.release"
    )


@router.post("/held/{version_no}/reject")
@requires(PERMISSION)
async def reject(version_no: int, request: Request, staff: Staff, client: Client) -> Response:
    return await _call(
        client,
        staff,
        request,
        f"/held/{version_no}/reject",
        route="onboarding_settings.reject",
        body=True,
    )


@router.get("/rejection-reasons")
@requires(PERMISSION)
async def reasons(request: Request, staff: Staff, client: Client) -> Response:
    return await _call(
        client, staff, request, "/rejection-reasons", route="onboarding_settings.reasons"
    )


@router.post("/rejection-reasons")
@requires(PERMISSION)
async def add_reason(request: Request, staff: Staff, client: Client) -> Response:
    return await _call(
        client,
        staff,
        request,
        "/rejection-reasons",
        route="onboarding_settings.add_reason",
        body=True,
    )


@router.patch("/rejection-reasons/{scope}/{code_key}")
@requires(PERMISSION)
async def rename_reason(
    scope: Literal["cancel", "hold"],
    code_key: Annotated[str, Path(pattern=_KEY)],
    request: Request,
    staff: Staff,
    client: Client,
) -> Response:
    return await _call(
        client,
        staff,
        request,
        f"/rejection-reasons/{scope}/{code_key}",
        route="onboarding_settings.rename_reason",
        body=True,
    )


@router.get("/core-data-fields")
@requires(PERMISSION)
async def core_fields(request: Request, staff: Staff, client: Client) -> Response:
    return await _call(
        client, staff, request, "/core-data-fields", route="onboarding_settings.core_fields"
    )


@router.patch("/core-data-fields/{field_key}")
@requires(PERMISSION)
async def patch_core_field(
    field_key: Annotated[str, Path(pattern=_KEY)],
    request: Request,
    staff: Staff,
    client: Client,
) -> Response:
    return await _call(
        client,
        staff,
        request,
        f"/core-data-fields/{field_key}",
        route="onboarding_settings.patch_core_field",
        body=True,
    )


@router.get("/workflow-versions")
@requires(PERMISSION)
async def workflow_versions(request: Request, staff: Staff, client: Client) -> Response:
    """Read only: a customer type's published workflow changes by publishing in the Configurator."""
    return await _call(
        client, staff, request, "/workflow-versions", route="onboarding_settings.workflow_versions"
    )
