"""Calls from this BFF to an internal service, authenticated with a short-lived service token.

The service token is minted per call by the session backend (`service_token_for`) and carries only
the user id, the session id and the tenant ids. No Okta token ever travels to a service.
"""

from __future__ import annotations

import os
import time

import httpx
from app.logging import get_logger
from fastapi import HTTPException

log = get_logger(__name__)

USER_SERVICE_AUDIENCE = "user-service"
_TIMEOUT_SECONDS = 5.0


def user_service_url() -> str:
    return os.getenv("USER_SERVICE_URL", "http://localhost:8003").rstrip("/")


async def call_service(token: str, method: str, url: str) -> httpx.Response:
    """Send one request with the token as `Authorization: Bearer`. A transport failure is 502."""
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            response = await client.request(
                method, url, headers={"Authorization": f"Bearer {token}"}
            )
    except httpx.HTTPError as e:
        log.warning(
            "service_call_failed",
            error=type(e).__name__,
            duration_ms=round((time.monotonic() - started) * 1000, 2),
        )
        raise HTTPException(status_code=502, detail="Service unavailable") from e
    log.info(
        "service_called",
        status_code=response.status_code,
        duration_ms=round((time.monotonic() - started) * 1000, 2),
    )
    return response
