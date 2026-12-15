"""Calls from this BFF to the workflow runner (``services/mckesson-onboard-workflow-runner``).

Today there is one: a bounced invitation email (``forward_invitation_bounce``). The BFF has
already recorded the bounce on the user; the runner finds the cases that wait on that person and
gives each one the event, so the workflow can raise its task. The runner decides everything about
cases and steps: this module only names the user and Okta's event id.

Server to server with the ``event-source`` key of the runner (Okta's side: a system event with no
person behind it), sent as ``X-Service-Token``. It never raises: it runs after Okta has its answer.
Nothing here logs an address or the key: the Okta event id and the user uid only (ADR-0005).
"""

from __future__ import annotations

import os
import time

import httpx
from app.logging import get_logger

log = get_logger(__name__)

# Applied per phase by httpx, hence connect and the rest (as the user-service call does).
_TIMEOUT = httpx.Timeout(5.0, connect=2.0)


def workflow_runner_url() -> str:
    return os.getenv("WORKFLOW_RUNNER_URL", "http://localhost:8004").rstrip("/")


async def forward_invitation_bounce(
    user_uid: str, okta_event_id: str | None, occurred_at: str | None
) -> None:
    """Tell the runner that this person's invitation email bounced.

    A failure is logged as ``bounce_not_forwarded`` (ERROR) with the Okta event id, so the bounce
    can be found in Okta's System Log; there is no retry (the hook has already answered Okta, so
    it will not send the event again).
    """
    token = os.getenv("WORKFLOW_RUNNER_EVENT_SOURCE_TOKEN", "").strip()
    if not token or okta_event_id is None:
        log.error(
            "bounce_not_forwarded",
            event_id=okta_event_id,
            reason="not_configured" if not token else "no_event_id",
        )
        return

    body: dict[str, str] = {"user_uid": user_uid, "okta_event_id": okta_event_id}
    if occurred_at is not None:
        body["occurred_at"] = occurred_at
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(
                f"{workflow_runner_url()}/invitation-bounces",
                json=body,
                headers={"X-Service-Token": token},
            )
    except httpx.HTTPError as e:
        log.error(
            "bounce_not_forwarded",
            event_id=okta_event_id,
            reason="unreachable",
            error_type=type(e).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        return

    duration_ms = round((time.perf_counter() - started) * 1000)
    if not response.is_success:
        log.error(
            "bounce_not_forwarded",
            event_id=okta_event_id,
            reason="bad_status",
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        return
    try:
        data = response.json()
    except ValueError:
        data = None
    cases = data.get("case_uids") if isinstance(data, dict) else None
    log.info(
        "bounce_forwarded",
        event_id=okta_event_id,
        user_uid=user_uid,
        matched=len(cases) if isinstance(cases, list) else None,
        duration_ms=duration_ms,
    )
