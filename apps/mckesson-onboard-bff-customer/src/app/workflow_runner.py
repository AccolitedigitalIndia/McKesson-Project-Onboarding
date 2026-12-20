"""Calls from this BFF to the workflow runner (``services/mckesson-onboard-workflow-runner``).

Today there is one: a bounced invitation email (``forward_invitation_bounce``). The BFF has
already recorded the bounce on the user; the runner finds the cases that wait on that person and
gives each one the event, so the workflow can raise its task. The runner decides everything about
cases and steps: this module only names the user and Okta's event id.

Server to server with the ``bff-customer`` key of the runner (its own: it opens no other route; no
person behind it), sent as ``X-Service-Token``. It never raises: it runs after Okta has its answer.
Nothing here logs an address or the key: the Okta event id and the user uid only (ADR-0005).
"""

from __future__ import annotations

import asyncio
import os
import time

import httpx
from app.logging import get_logger

log = get_logger(__name__)

# Applied per phase by httpx, hence connect and the rest (as the user-service call does).
_TIMEOUT = httpx.Timeout(5.0, connect=2.0)


# Tries in all (the first plus three more), waiting this long before each one. The call runs in a
# background task after Okta has its answer, so the wait delays nobody; it stays short because the
# call is for a runner that is restarting. The route is idempotent (key: Okta event id + case).
_DELAYS = (0.5, 1.0, 2.0)


def workflow_runner_url() -> str:
    return os.getenv("WORKFLOW_RUNNER_URL", "http://localhost:8004").rstrip("/")


async def forward_invitation_bounce(
    user_uid: str, okta_event_id: str | None, occurred_at: str | None
) -> None:
    """Tell the runner that this person's invitation email bounced.

    A connection error or a 5xx is tried again (four tries, 0.5 s, 1 s and 2 s apart); any other
    answer is final. A ``WORKFLOW_RUNNER_URL`` that is not a URL (``httpx.InvalidURL``, which is not
    an ``httpx.HTTPError``) is final at once: trying again cannot fix it. When it still fails it is
    logged as ``bounce_not_forwarded`` (ERROR) with the Okta event id, so the bounce can be found in
    Okta's System Log. Nothing is kept here for later (the hook has already answered Okta, so it
    will not send the event again), but nothing is lost either: the bounce was recorded on the
    contact first, and the runner passes on every recorded bounce that never reached its case
    (``BOUNCE_RECONCILE_SECONDS``, ``runtime/bounces.py`` there).
    """
    token = os.getenv("WORKFLOW_RUNNER_TOKEN", "").strip()
    if not token or okta_event_id is None or occurred_at is None:
        reason = (
            "not_configured"
            if not token
            else "no_event_id"
            if okta_event_id is None
            else "no_occurred_at"
        )
        log.error("bounce_not_forwarded", event_id=okta_event_id, reason=reason)
        return

    body = {"user_uid": user_uid, "okta_event_id": okta_event_id, "occurred_at": occurred_at}
    started = time.perf_counter()
    response: httpx.Response | None = None
    error_type: str | None = None
    attempts = 0
    for delay in (0.0, *_DELAYS):
        if delay:
            await asyncio.sleep(delay)
        attempts += 1
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                response = await client.post(
                    f"{workflow_runner_url()}/invitation-bounces",
                    json=body,
                    headers={"X-Service-Token": token},
                )
        except httpx.InvalidURL as e:
            log.error(
                "bounce_not_forwarded",
                event_id=okta_event_id,
                reason="bad_url",
                error_type=type(e).__name__,
                attempts=attempts,
                duration_ms=round((time.perf_counter() - started) * 1000),
            )
            return
        except httpx.HTTPError as e:
            response, error_type = None, type(e).__name__
            continue
        error_type = None
        if response.status_code < 500:
            break

    duration_ms = round((time.perf_counter() - started) * 1000)
    if response is None:
        log.error(
            "bounce_not_forwarded",
            event_id=okta_event_id,
            reason="unreachable",
            error_type=error_type,
            attempts=attempts,
            duration_ms=duration_ms,
        )
        return
    if not response.is_success:
        log.error(
            "bounce_not_forwarded",
            event_id=okta_event_id,
            reason="bad_status",
            status_code=response.status_code,
            attempts=attempts,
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
        attempts=attempts,
        duration_ms=duration_ms,
    )
