"""Ask the invitation service what Okta says about an account.

Used by email to close an okta_js password reset (the browser runs Okta's reset, so the BFF cannot
see whether it finished), and by Okta user id in the Okta event hook, to read the real status after
an activation or a password change (MPL344-D1). The invitation service holds the Okta Management
API credentials and answers read only: the account's status, when the password last changed, and
the Okta user id (`sub`).

Server to server with the shared INVITATION_SERVICE_API_KEY, like `invitation_client`.
Never logs the email address, the key or response bodies.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from app.logging import get_logger
from app.signin.config import SigninConfig
from app.signin.gateway import GatewayError

logger = get_logger(__name__)

_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class RecoveryState:
    status: str  # Okta's user status, e.g. ACTIVE, LOCKED_OUT, RECOVERY
    password_changed: datetime | None  # Okta's passwordChanged, timezone aware
    sub: str  # the Okta user id


async def get_recovery_state(config: SigninConfig, email: str) -> RecoveryState | None:
    """The account's state, or None when Okta has no user for this address.

    Raises GatewayError when the service is not configured, and httpx errors on a failure
    (timeout, 5xx), so the caller can show the support-reference screen.
    """
    return await _fetch(config, {"email": email}, _TIMEOUT_SECONDS)


async def get_account_state_by_okta_id(
    config: SigninConfig, okta_user_id: str, *, timeout: httpx.Timeout | float = _TIMEOUT_SECONDS
) -> RecoveryState | None:
    """The state of the Okta account with this id, or None when Okta has no such user.

    Raises like `get_recovery_state`. The Okta event hook passes a short `timeout`: Okta waits
    about 3 seconds for its answer.
    """
    return await _fetch(config, {"okta_user_id": okta_user_id}, timeout)


async def _fetch(
    config: SigninConfig, body: dict[str, str], timeout: httpx.Timeout | float
) -> RecoveryState | None:
    if not config.invitation_service_url or not config.invitation_service_api_key:
        logger.error("recovery_state_failed", reason="not_configured")
        raise GatewayError("invitation service is not configured")

    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{config.invitation_service_url}/invitationService/recovery-state",
                json=body,
                headers={"X-API-Key": config.invitation_service_api_key},
            )
    except httpx.HTTPError as e:
        logger.error(
            "recovery_state_failed",
            reason="unreachable",
            error_type=type(e).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        raise

    duration_ms = round((time.perf_counter() - started) * 1000)
    if response.status_code == 404:
        logger.info("recovery_state_fetched", outcome="not_found", duration_ms=duration_ms)
        return None
    if not response.is_success:
        logger.error(
            "recovery_state_failed",
            reason="bad_status",
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        response.raise_for_status()  # httpx.HTTPStatusError is an httpx.HTTPError
        raise GatewayError("unexpected invitation service answer")

    state = _parse(response, duration_ms)
    logger.info("recovery_state_fetched", outcome="found", duration_ms=duration_ms)
    return state


def _parse(response: httpx.Response, duration_ms: int) -> RecoveryState:
    """The service's answer as a RecoveryState, or GatewayError when it is not what we expect.

    A malformed body must not become a bare 500: the caller treats a GatewayError like an
    unreachable service. A timestamp without an offset is taken as UTC (Okta's are UTC).
    """
    try:
        body = response.json()
        changed = body.get("password_changed")
        password_changed = None
        if changed:
            password_changed = datetime.fromisoformat(str(changed).replace("Z", "+00:00"))
            if password_changed.tzinfo is None:
                password_changed = password_changed.replace(tzinfo=UTC)
        return RecoveryState(
            status=str(body["status"]),
            password_changed=password_changed,
            sub=str(body["sub"]),
        )
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        logger.error(
            "recovery_state_failed",
            reason="malformed_answer",
            error_type=type(e).__name__,
            duration_ms=duration_ms,
        )
        raise GatewayError("the invitation service answer could not be read") from e
