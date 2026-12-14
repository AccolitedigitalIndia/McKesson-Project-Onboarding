"""The workflow runner page (a dev and demo tool), served through the staff BFF.

``GET /wf-runner`` loads the worker's own runner page (``services/mckesson-onboard-workflow-runner``
test UI) and ``/wf-runner/api/**`` carries the calls the page makes to the worker. The page needs no
token and no tenant header: this service adds both (the person's tenants, read from the database),
and whatever the browser sends for them is dropped.

Off unless ``WF_RUNNER_UI=true`` (the routes do not exist otherwise: 404), and only for staff who
may manage roles or hold the ``wf_runner`` role (dev and QA only), because the page can raise any
event and move an onboarding's clock. It cannot edit the workflow definition: the worker's
``/configurator`` routes need ``configurator.access``. The worker must run with
``WORKER_TEST_UI=true`` too, else it answers 404.
"""

from __future__ import annotations

import os
import re

from app.deps import Staff
from app.routes.workflow import Client, _call
from authz_core import requires_any
from fastapi import APIRouter, HTTPException, Request, Response

# The administrator, or a person with the wf_runner role. The role and its permission are created by
# WFRUNNER_0001 in dev and QA only and exist in no other environment.
RUNNER_PERMISSIONS = ("roles.manage", "wf_runner.access")
_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")
# The first segments of the worker routes the page uses: nothing else is reachable from here.
_ALLOWED = {
    "tasks",
    "events",
    "outbox",
    "documents",
    "configurator",
    "test-ui",
    "onboardings",  # handoff readiness: GET /onboardings/{id}/milestones
    "staff",  # who holds a role, for the task owner picker: GET /staff?role=
}
_BASE = "/wf-runner/api"
_INJECT = f'<script>window.WF_API_BASE = "{_BASE}";</script>'

router = APIRouter(tags=["wf-runner"], include_in_schema=False)


def enabled() -> bool:
    return (os.getenv("WF_RUNNER_UI") or "").strip().lower() == "true"


@router.get("/wf-runner")
@requires_any(*RUNNER_PERMISSIONS)
async def page(staff: Staff, client: Client) -> Response:
    upstream = await _call(client, staff, "GET", "/wf-runner", route="wf_runner.page")
    if upstream.status_code != 200:
        return upstream
    html = upstream.body.decode().replace("</head>", f"{_INJECT}</head>", 1)
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@router.api_route(_BASE + "/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@requires_any(*RUNNER_PERMISSIONS)
async def api(path: str, request: Request, staff: Staff, client: Client) -> Response:
    segments = path.split("/")
    if not all(_SEGMENT.fullmatch(s) for s in segments) or segments[0] not in _ALLOWED:
        raise HTTPException(status_code=404, detail="Not found")
    return await _call(
        client,
        staff,
        request.method,
        f"/{path}",
        route="wf_runner.api",
        params=dict(request.query_params),
        content=await request.body(),
        content_type=request.headers.get("content-type"),
    )
