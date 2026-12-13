"""Call the invitation service to send a pending customer a new invitation email.

Used by "Request a new invitation" (expired link, locked verification) when the browser drives Okta
(SIGNIN_TRANSPORT=okta_js): Okta's own screens cannot reissue a link, the invitation service can.

Server to server with the shared INVITATION_SERVICE_API_KEY (no signed-in user exists yet, so the
session service tokens are not usable). The caller must never tell the customer whether the address
had an invitation: every outcome except a failure is answered the same way.

Never logs the email address, the key or response bodies.
"""

from __future__ import annotations

import time
from enum import StrEnum

import httpx
from app.logging import get_logger
from app.signin.config import SigninConfig
from app.signin.gateway import GatewayError

logger = get_logger(__name__)

_TIMEOUT_SECONDS = 10.0


class ResendOutcome(StrEnum):
    SENT = "sent"
    NO_INVITATION = "no_invitation"  # nothing pending for this address (404)
    ALREADY_ACTIVE = "already_active"  # the person has an account; they sign in (409)


async def request_new_invitation(config: SigninConfig, email: str) -> ResendOutcome:
    """Ask the invitation service to send `email` a new invitation.

    Raises GatewayError when the service is not configured, and httpx errors on a failure
    (timeout, 5xx), so the caller can show the support-reference screen.
    """
    if not config.invitation_service_url or not config.invitation_service_api_key:
        logger.error("invitation_resend_failed", reason="not_configured")
        raise GatewayError("invitation service is not configured")

    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            response = await client.post(
                f"{config.invitation_service_url}/invitationService/resend",
                json={"email": email},
                headers={"X-API-Key": config.invitation_service_api_key},
            )
    except httpx.HTTPError as e:
        logger.error(
            "invitation_resend_failed",
            reason="unreachable",
            error_type=type(e).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        raise

    duration_ms = round((time.perf_counter() - started) * 1000)
    if response.status_code == 404:
        logger.info("invitation_resend_completed", outcome="no_invitation", duration_ms=duration_ms)
        return ResendOutcome.NO_INVITATION
    if response.status_code == 409:
        logger.info(
            "invitation_resend_completed", outcome="already_active", duration_ms=duration_ms
        )
        return ResendOutcome.ALREADY_ACTIVE
    if response.is_success:
        logger.info("invitation_resend_completed", outcome="sent", duration_ms=duration_ms)
        return ResendOutcome.SENT
    logger.error(
        "invitation_resend_failed",
        reason="bad_status",
        status_code=response.status_code,
        duration_ms=duration_ms,
    )
    response.raise_for_status()  # httpx.HTTPStatusError is an httpx.HTTPError
    raise GatewayError("unexpected invitation service answer")
