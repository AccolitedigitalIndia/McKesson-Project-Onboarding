from __future__ import annotations

import hmac
import uuid
from typing import Annotated

from fastapi import Depends, Header, Request
from mckesson_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.access_repository import AccessRepository
from app.access_service import AccessService
from app.db import get_session
from app.errors import ApiError
from app.repository import UserRepository
from app.service import UserService

log = get_logger(__name__)


def get_actor_uid(x_actor_uid: Annotated[uuid.UUID | None, Header()] = None) -> uuid.UUID | None:
    """Who is making the change, for created_by / updated_by.

    Attribution only, not authentication: the service is internal-only and never exposed. Absent
    means NULL. To be replaced by the caller's real identity when authentication is added.
    """
    return x_actor_uid


def get_repository(session: Annotated[AsyncSession, Depends(get_session)]) -> UserRepository:
    return UserRepository(session)


def get_user_service(
    request: Request, repo: Annotated[UserRepository, Depends(get_repository)]
) -> UserService:
    return UserService(repo, inactive_days_default=request.app.state.inactive_user_days)


def get_access_repository(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AccessRepository:
    return AccessRepository(session)


def get_access_service(
    repo: Annotated[AccessRepository, Depends(get_access_repository)],
) -> AccessService:
    return AccessService(repo)


def require_service_token(
    request: Request, x_service_token: Annotated[str | None, Header()] = None
) -> str:
    """Only a calling service may call: it sends its own key in ``X-Service-Token``. Returns the
    name of the service that key belongs to (the route then decides whether that service may call).

    ``X-Actor-Uid`` is attribution and is only believed because of this check. Every key is
    compared in constant time, with no early exit, so the time taken says nothing about which key
    was close. Not applied to /health and /ready.
    """
    expected: dict[str, str] | None = request.app.state.service_tokens
    if not expected:
        # Never an allow: with no key configured nothing can prove it, so every call is refused.
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        log.error("service_token_unconfigured", route=route)  # the setting, never a value
        raise ApiError(401, "unauthorized", "A valid service token is required")
    presented = (x_service_token or "").encode()
    caller: str | None = None
    for name, key in expected.items():
        if hmac.compare_digest(presented, key.encode()) and x_service_token is not None:
            caller = name
    if caller is None:
        raise ApiError(401, "unauthorized", "A valid service token is required")
    return caller
