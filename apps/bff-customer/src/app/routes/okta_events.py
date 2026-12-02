"""Okta event hook receiver: /webhooks/okta/events.

Okta calls this route (server to server, no user session) when a subscribed event happens. Two
requests matter:

* `GET`  - the one-time verification when the hook is registered. Okta sends the header
  `x-okta-verification-challenge`; we must answer `{"verification": "<that value>"}`.
* `POST` - the events: `{"data": {"events": [{"eventType", "uuid", "outcome", "target", ...}]}}`.

Every event is logged (ids and outcome, nothing personal) and acknowledged with 200. An invited
person becomes `active` when their sign-up completes in this app (`activate_on_signup`, called from
`/auth/signin/okta/complete`), not from an Okta event.

One event is acted on: a bounced email (`system.email.delivery`, FAILURE, reason `bounce`) goes to
`app.email_bounces.handle_email_bounce`, which records it through the user-service in a background
task, after Okta has its answer. Subscribe the hook to Okta's "Email delivery" event for it.

Auth: Okta sends the secret you typed in the hook's "Authentication secret" field as the
`Authorization` header (or, if you used a custom header field, as `X-Okta-Hook-Secret`). It must
equal `OKTA_EVENT_HOOK_SECRET`. With the variable unset the route answers 503, so a deployment
that never configured it does not accept anonymous calls.
"""

from __future__ import annotations

import hmac
import os
from typing import Any

from app.email_bounces import EMAIL_DELIVERY_EVENT, email_bounce_from_event, handle_email_bounce
from app.logging import get_logger
from authz_core import public
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, status

log = get_logger(__name__)

router = APIRouter(prefix="/webhooks/okta", tags=["webhooks"])


def _check_secret(authorization: str | None, x_okta_hook_secret: str | None) -> None:
    expected = os.getenv("OKTA_EVENT_HOOK_SECRET", "").strip()
    if not expected:
        log.warning("okta_event_hook_rejected", reason="secret_not_configured")
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Okta event hook is not configured"
        )
    supplied = x_okta_hook_secret or authorization or ""
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        log.warning("okta_event_hook_rejected", reason="bad_secret")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing secret")


@router.get("/events")
@public
async def verify_event_hook(
    authorization: str | None = Header(default=None),
    x_okta_hook_secret: str | None = Header(default=None),
    x_okta_verification_challenge: str | None = Header(default=None),
) -> dict[str, str]:
    """Okta's one-time ownership check: echo the challenge back."""
    _check_secret(authorization, x_okta_hook_secret)
    if not x_okta_verification_challenge:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing verification challenge")
    log.info("okta_event_hook_verified")
    return {"verification": x_okta_verification_challenge}


def _target_user_id(event: dict[str, Any]) -> str | None:
    """The Okta id of the user the event is about (the `User` target), if there is one."""
    targets = event.get("target")
    if isinstance(targets, list):
        for target in targets:
            if isinstance(target, dict) and target.get("type") == "User":
                value = target.get("id")
                return value if isinstance(value, str) else None
    return None


@router.post("/events")
@public
async def receive_events(
    request: Request,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(default=None),
    x_okta_hook_secret: str | None = Header(default=None),
) -> dict[str, int]:
    """Acknowledge a batch of Okta events. Logs ids and outcomes only (no emails or names)."""
    _check_secret(authorization, x_okta_hook_secret)
    try:
        body = await request.json()
    except ValueError:
        log.warning("okta_event_hook_rejected", reason="invalid_json")
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Body is not valid JSON") from None

    data = body.get("data") if isinstance(body, dict) else None
    events = data.get("events") if isinstance(data, dict) else None
    if not isinstance(events, list):
        log.warning("okta_event_hook_rejected", reason="no_events")
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Body has no data.events list")

    received = 0
    for event in events:
        if not isinstance(event, dict):
            continue
        outcome = event.get("outcome")
        result = outcome.get("result") if isinstance(outcome, dict) else None
        okta_user_id = _target_user_id(event)
        log.info(
            "okta_event_received",
            event_type=event.get("eventType"),
            event_id=event.get("uuid"),
            result=result,
            okta_user_id=okta_user_id,
        )
        # TODO: drive every Okta event through the workflow engine instead of acting on it here.
        # Handling events in the BFF bypasses the engine, so retries, ordering and state
        # transitions are not owned by the workflow and can drift from it. Once the engine
        # (Temporal, `packages/js/workflows` is only stubs today) exists, this route should only
        # verify, log and hand each event to it.
        if event.get("eventType") == EMAIL_DELIVERY_EVENT:
            bounce = email_bounce_from_event(event)
            if bounce is not None:
                # After the response: Okta gives up after about 3 seconds, however many bounces
                # the batch holds.
                background_tasks.add_task(handle_email_bounce, bounce)
        received += 1
    return {"received": received}
