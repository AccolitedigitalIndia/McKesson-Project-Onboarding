from __future__ import annotations

import hmac
import logging
import uuid
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import ApiError
from app.repository import UserRepository

logger = logging.getLogger("user_service")


def get_actor_uid(x_actor_uid: Annotated[uuid.UUID | None, Header()] = None) -> uuid.UUID | None:
    """Who is making the change, for created_by / updated_by.

    Attribution only, not authentication: the service is internal-only and never exposed. Absent
    means NULL. To be replaced by the caller's real identity when authentication is added.
    """
    return x_actor_uid


def get_repository(session: Annotated[AsyncSession, Depends(get_session)]) -> UserRepository:
    return UserRepository(session)


def require_service_token(
    request: Request, x_service_token: Annotated[str | None, Header()] = None
) -> None:
    """Only the BFF may call: it sends the shared secret in ``X-Service-Token``.

    ``X-Actor-Uid`` is attribution and is only believed because of this check. The comparison is
    constant-time. Not applied to /health and /ready.
    """
    expected: str | None = request.app.state.service_token
    if not expected:
        # Never an allow: with no secret configured nothing can prove it, so every call is refused.
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        logger.error("service_token_unconfigured route=%s", route)  # the setting, never a value
        raise ApiError(401, "unauthorized", "A valid service token is required")
    if x_service_token is None or not hmac.compare_digest(
        x_service_token.encode(), expected.encode()
    ):
        raise ApiError(401, "unauthorized", "A valid service token is required")
