"""Who may call: the shared service token."""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import Header, Request

from app.errors import ApiError


def require_service_token(
    request: Request, x_service_token: Annotated[str | None, Header()] = None
) -> None:
    """Only a trusted caller (a BFF or an adapter) may send events: it sends the shared secret in
    ``X-Service-Token``. The comparison is constant-time. Not applied to /health and /ready."""
    expected: str | None = request.app.state.service_token
    if expected is None:
        if request.app.state.allow_unauthenticated:  # Settings built by hand in a test
            return
        raise ApiError(401, "unauthorized", "The service has no service token configured")
    if x_service_token is None or not hmac.compare_digest(
        x_service_token.encode(), expected.encode()
    ):
        raise ApiError(401, "unauthorized", "A valid service token is required")
