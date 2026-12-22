"""The Temporal web UI (read only), served through the staff BFF.

``GET /temporal/**`` carries the browser's requests to the Temporal web UI inside the cluster, so
the UI is reachable only by signed-in staff who may use the workflow runner, and the browser never
talks to Temporal directly. The UI must be configured with the public path ``/temporal``
(``TEMPORAL_UI_PUBLIC_PATH``): its pages, assets and ``/temporal/api`` calls then arrive here with
the prefix and are passed on unchanged.

Off unless ``TEMPORAL_UI_PROXY=true`` (the route does not exist otherwise: 404).
``TEMPORAL_UI_INTERNAL_URL`` is the UI's address in the cluster (``http://temporal-web:8080``).
Only GET and HEAD go through: the UI can also terminate and signal workflows, and those calls are
refused here (405). Nothing of the person's session, cookie or authorization header is sent on; the
UI has no sign-in of its own.
"""

from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator
from typing import Annotated

import httpx
from app.deps import Staff
from app.env_guard import switch_is_on
from app.routes.wf_runner import RUNNER_PERMISSIONS
from authz_core import requires_any
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from mckesson_logging import get_logger

log = get_logger(__name__)

router = APIRouter(tags=["temporal-ui"], include_in_schema=False)

_PREFIX = "/temporal"
# What goes back to the browser: the body's type and caching, nothing else of the upstream's headers
# (no cookies, no encoding: httpx has already decoded the body).
_RESPONSE_HEADERS = ("content-type", "cache-control", "etag", "last-modified")


def enabled() -> bool:
    return switch_is_on("TEMPORAL_UI_PROXY")  # refuses to boot outside local, dev and qa


def ui_url() -> str | None:
    value = (os.getenv("TEMPORAL_UI_INTERNAL_URL") or "").strip().rstrip("/")
    return value or None


async def get_ui_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        yield client


Client = Annotated[httpx.AsyncClient, Depends(get_ui_client)]


@router.api_route(_PREFIX, methods=["GET", "HEAD"])
@router.api_route(_PREFIX + "/{path:path}", methods=["GET", "HEAD"])
@requires_any(*RUNNER_PERMISSIONS)
async def temporal_ui(request: Request, staff: Staff, client: Client, path: str = "") -> Response:
    base = ui_url()
    if base is None:
        log.error("temporal_ui_not_configured")
        raise HTTPException(status_code=503, detail="The Temporal UI is not configured")
    # request.url.path keeps the prefix (and the encoding) the UI expects
    target = f"{base}{request.url.path}"
    if request.url.query:
        target += f"?{request.url.query}"  # as sent: repeated parameters stay repeated
    started = time.perf_counter()
    try:
        upstream = await client.request(
            request.method,
            target,
            headers={"accept": request.headers.get("accept", "*/*")},
        )
    except httpx.HTTPError as exc:
        log.error(
            "temporal_ui_call_failed",
            error_type=type(exc).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        raise HTTPException(status_code=502, detail="The Temporal UI is not reachable") from None
    log.info(
        "temporal_ui_called",
        method=request.method,
        status=upstream.status_code,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    out = Response(content=upstream.content, status_code=upstream.status_code)
    for name in _RESPONSE_HEADERS:
        if (value := upstream.headers.get(name)) is not None:
            out.headers[name] = value
    return out
