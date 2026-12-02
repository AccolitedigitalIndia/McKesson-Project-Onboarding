"""Okta event hook receiver: /webhooks/okta/events.

Okta calls this route (server to server, no user session) when a subscribed event happens, for
example `user.account.update_password`. Two requests matter:

* `GET`  - the one-time verification when the hook is registered. Okta sends the header
  `x-okta-verification-challenge`; we must answer `{"verification": "<that value>"}`.
* `POST` - the events: `{"data": {"events": [{"eventType", "uuid", "outcome", "target", ...}]}}`.

Every event is logged (ids and outcome, nothing personal) and acknowledged with 200. Each event is
handed to the processor registered for its type (`app.okta_events`); a type with no processor is
logged and ignored. To support a new event, add a processor there; this route does not change.
Today one processor changes data: a successful `user.account.update_password` means the person
finished the invitation in Okta, so the `invited` user holding that Okta id becomes `active`.

Auth: Okta sends the secret you typed in the hook's "Authentication secret" field as the
`Authorization` header (or, if you used a custom header field, as `X-Okta-Hook-Secret`). It must
equal `OKTA_EVENT_HOOK_SECRET`. With the variable unset the route answers 503, so a deployment
that never configured it does not accept anonymous calls.
"""

from __future__ import annotations

import hmac
import os

from app.logging import get_logger
from app.okta_events import EventResult, OktaEvent, dispatch
from fastapi import APIRouter, Header, HTTPException, Request, status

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


@router.post("/events")
async def receive_events(
    request: Request,
    authorization: str | None = Header(default=None),
    x_okta_hook_secret: str | None = Header(default=None),
) -> dict[str, int]:
    """Acknowledge a batch of Okta events, handing each to the processor for its type.

    Logs ids and outcomes only (no emails or names). `activated` counts the events whose
    processor changed data.
    """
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
    activated = 0
    for event in events:
        if not isinstance(event, dict):
            continue
        parsed = OktaEvent.from_raw(event)
        log.info(
            "okta_event_received",
            event_type=parsed.event_type,
            event_id=parsed.event_id,
            result=parsed.result,
            okta_user_id=parsed.okta_user_id,
        )
        received += 1
        if await dispatch(parsed) is EventResult.APPLIED:
            activated += 1
    return {"received": received, "activated": activated}
