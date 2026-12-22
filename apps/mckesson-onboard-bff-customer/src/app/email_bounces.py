"""Invitation email bounces reported by Okta (MPL-348, AC6).

Okta reports email delivery in `system.email.delivery` events, which the Okta event hook
(`app/routes/okta_events.py`) receives. A bounce looks like this (checked in the dev org):

    {"eventType": "system.email.delivery",
     "uuid": "<event id>",
     "published": "<when>",
     "actor": {"type": "SystemPrincipal", ...},
     "outcome": {"result": "FAILURE", "reason": "bounce"},
     "target": [{"id": "<the bounced address>", "type": "email", ...}]}

The target is the address, not the Okta user, so the person is found by email. The same event type
also reports delivered, deferred and dropped emails; only a bounce is handled here.

`handle_email_bounce` records the bounce through the user-service
(`POST /users/invitation-bounces`), which finds the external user still `invited` at that address.
Server to server with this service's own USER_SERVICE_TOKEN sent as `X-Service-Token` (Okta's
call has no user session, so the session service tokens are not usable). The address is personal
data: never log it, log the Okta event id and the user uid.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx
from app.logging import get_logger
from app.service_calls import user_service_url
from app.workflow_runner import forward_invitation_bounce

log = get_logger(__name__)

# The hook answers Okta before this runs (a background task), so this bounds the user-service call
# itself, not Okta's ~3 second wait. httpx applies each value per phase, hence connect and the rest.
_TIMEOUT = httpx.Timeout(5.0, connect=2.0)

EMAIL_DELIVERY_EVENT = "system.email.delivery"
_BOUNCE_REASON = "bounce"
# `outcome.reason` is free text from Okta (it could carry a mail server's diagnostic, even an
# address): only these values are logged as they are, anything else as "other".
_KNOWN_REASONS = frozenset({"bounce", "deferred", "dropped", "delivered"})


@dataclass(frozen=True)
class EmailBounce:
    okta_event_id: str | None
    occurred_at: datetime | None  # Okta's `published` time, when it is a valid timezone-aware one
    email: str = field(repr=False)  # personal data: kept out of repr so it cannot reach a log


def _published_at(event: dict[str, Any]) -> datetime | None:
    """Okta's `published` time (ISO 8601, e.g. `2026-11-30T14:26:04.000Z`); None if unusable.

    Dropping a bad value lets the user-service use the time of the call instead of rejecting the
    whole bounce.
    """
    published = event.get("published")
    if not isinstance(published, str):
        return None
    try:
        parsed = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _loggable_reason(reason: object) -> str:
    value = str(reason or "").strip().lower()
    return value if value in _KNOWN_REASONS else "other"


def _email_target(event: dict[str, Any]) -> str | None:
    """The bounced address: the id of the `email` target (Okta's `alternateId` as a fallback)."""
    targets = event.get("target")
    if not isinstance(targets, list):
        return None
    for target in targets:
        if not isinstance(target, dict) or str(target.get("type", "")).lower() != "email":
            continue
        for key in ("id", "alternateId"):
            value = target.get(key)
            if isinstance(value, str) and "@" in value:
                return value.strip()
    return None


def email_bounce_from_event(event: dict[str, Any]) -> EmailBounce | None:
    """The bounce in an Okta `system.email.delivery` event, or None if the event is not a bounce.

    The caller checks the event type first. Delivered, deferred and dropped emails are not bounces
    and return None (deferred is a temporary delay that Okta retries).
    """
    outcome = event.get("outcome")
    outcome = outcome if isinstance(outcome, dict) else {}
    result = outcome.get("result")
    reason = outcome.get("reason")
    event_id = event.get("uuid") if isinstance(event.get("uuid"), str) else None
    if result != "FAILURE" or str(reason or "").strip().lower() != _BOUNCE_REASON:
        if result == "FAILURE":
            log.info(
                "email_delivery_failure_ignored", event_id=event_id, reason=_loggable_reason(reason)
            )
        return None
    email = _email_target(event)
    if email is None:
        log.warning("email_bounce_target_missing", event_id=event_id)
        return None
    return EmailBounce(okta_event_id=event_id, occurred_at=_published_at(event), email=email)


async def handle_email_bounce(bounce: EmailBounce) -> None:
    """Record that an invitation email bounced, on the user still `invited` at that address.

    Runs as a background task after the hook has answered Okta, and never raises (there is nobody
    left to answer). A failure is logged as `email_bounce_not_recorded` (ERROR) with the Okta event
    id, so the bounce can be found in Okta's System Log. A process that stops before the task runs
    loses the bounce the same way: the event is still in the System Log.

    Once recorded, the bounce is passed to the workflow runner (``app.workflow_runner``), which
    finds the cases that wait on that person and gives each the event, so the invitation workflow
    sees it. A failed pass is only logged (``bounce_not_forwarded``): there is no retry.
    """
    occurred_at = bounce.occurred_at.isoformat() if bounce.occurred_at is not None else None
    log.info("email_bounce_received", event_id=bounce.okta_event_id, occurred_at=occurred_at)
    token = os.getenv("USER_SERVICE_TOKEN", "").strip()
    if not token or bounce.okta_event_id is None:
        log.error(
            "email_bounce_not_recorded",
            event_id=bounce.okta_event_id,
            reason="not_configured" if not token else "no_event_id",
        )
        return

    body: dict[str, str] = {"email": bounce.email, "okta_event_id": bounce.okta_event_id}
    if occurred_at is not None:
        body["occurred_at"] = occurred_at
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(
                f"{user_service_url()}/users/invitation-bounces",
                json=body,
                headers={"X-Service-Token": token},
            )
    except httpx.HTTPError as e:
        log.error(
            "email_bounce_not_recorded",
            event_id=bounce.okta_event_id,
            reason="unreachable",
            error_type=type(e).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        return

    duration_ms = round((time.perf_counter() - started) * 1000)
    if response.status_code == 404:
        # No external user is still `invited` at this address (active, disabled or unknown). Only
        # the user's status is checked, not which kind of Okta email bounced.
        log.info("email_bounce_unmatched", event_id=bounce.okta_event_id, duration_ms=duration_ms)
        return
    if not response.is_success:
        log.error(
            "email_bounce_not_recorded",
            event_id=bounce.okta_event_id,
            reason="bad_status",
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        return
    try:
        data = response.json()
    except ValueError:
        data = None
    user_uid = data.get("uid") if isinstance(data, dict) else None
    log.info(
        "invitation_bounced",
        event_id=bounce.okta_event_id,
        user_uid=user_uid,
        duration_ms=duration_ms,
    )
    if isinstance(user_uid, str) and user_uid:
        await forward_invitation_bounce(user_uid, bounce.okta_event_id, occurred_at)
    else:
        log.error("bounce_not_forwarded", event_id=bounce.okta_event_id, reason="no_user_uid")
