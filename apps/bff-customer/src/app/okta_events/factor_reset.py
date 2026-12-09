"""Reset a reactivated customer's Okta factors through the invitation-service (MPL344-D1).

Okta's deactivate removes the password but keeps the passkey and email factors, so a reactivated
person would get their old passkey back. Okta refuses factor calls on a deactivated user (404), so
this runs at reactivation. After it the reactivation is a fresh set-up through the normal
activation screens. Server to server with INVITATION_SERVICE_API_KEY; ids only are sent
and logged.
"""

from __future__ import annotations

import time

import httpx
from app.logging import get_logger
from app.signin.config import load_signin_config

log = get_logger(__name__)

# Okta waits about 3 seconds for the whole batch.
_TIMEOUT = httpx.Timeout(2.0, connect=0.5)
_RETRYABLE_4XX = frozenset({408, 429})


class FactorResetError(Exception):
    """The reset could not be done now: the hook answers 5xx and Okta redelivers the event."""


def _is_retryable(response: httpx.Response) -> bool:
    """Whether sending the reset again can help.

    The invitation-service says so itself in `detail.retryable` when Okta failed (a bad Okta
    credential is a 502 that no redelivery cures). Without that field the status decides.
    """
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):  # not JSON, or JSON that is a list or a string
        detail = None
    if isinstance(detail, dict):
        retryable = detail.get("retryable")
        if isinstance(retryable, bool):
            return retryable
    return response.status_code >= 500 or response.status_code in _RETRYABLE_4XX


async def reset_factors(okta_user_id: str, *, event_id: str) -> bool:
    """Reset every factor of this Okta account. True when there is nothing left to reset.

    True also when Okta has no such user (INFO): the account is gone, so no old passkey can come
    back. False, logged as an ERROR, when it cannot be done and a retry would not help: the
    invitation-service is not configured, or the request is refused.
    Raises FactorResetError when a retry can help: unreachable, timeout, or an answer the
    invitation-service marks `detail.retryable` (without it: 5xx, 408, 429).
    """
    config = load_signin_config()
    if not config.invitation_service_url or not config.invitation_service_api_key:
        log.error("okta_factor_reset_failed", event_id=event_id, reason="not_configured")
        return False
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(
                f"{config.invitation_service_url}/invitationService/reset-factors",
                json={"okta_user_id": okta_user_id},
                headers={"X-API-Key": config.invitation_service_api_key},
            )
    except httpx.HTTPError as e:
        log.error(
            "okta_factor_reset_failed",
            event_id=event_id,
            okta_user_id=okta_user_id,
            reason="unreachable",
            error_type=type(e).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        raise FactorResetError("invitation-service unreachable") from e
    duration_ms = round((time.perf_counter() - started) * 1000)
    if response.status_code == 404:
        log.info(
            "okta_factors_reset",
            event_id=event_id,
            okta_user_id=okta_user_id,
            outcome="not_found",
            duration_ms=duration_ms,
        )
        return True
    if not response.is_success:
        retryable = _is_retryable(response)
        log.error(
            "okta_factor_reset_failed",
            event_id=event_id,
            okta_user_id=okta_user_id,
            reason="bad_status",
            status_code=response.status_code,
            retryable=retryable,
            duration_ms=duration_ms,
        )
        if retryable:
            raise FactorResetError(f"invitation-service answered {response.status_code}")
        return False
    log.info(
        "okta_factors_reset",
        event_id=event_id,
        okta_user_id=okta_user_id,
        outcome="reset",
        duration_ms=duration_ms,
    )
    return True
