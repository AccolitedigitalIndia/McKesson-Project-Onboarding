from __future__ import annotations

import hmac
import uuid
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.access_repository import AccessRepository
from app.access_service import AccessService
from app.db import get_session
from app.errors import ApiError
from app.repository import UserRepository
from app.service import UserService


def get_actor_uid(x_actor_uid: Annotated[uuid.UUID | None, Header()] = None) -> uuid.UUID | None:
    """Who is making the change, for created_by / updated_by.

    Attribution only, not authentication: the service is internal-only and never exposed. Absent
    means NULL. To be replaced by the caller's real identity when authentication is added.
    """
    return x_actor_uid


def get_repository(session: Annotated[AsyncSession, Depends(get_session)]) -> UserRepository:
    return UserRepository(session)


def get_user_service(repo: Annotated[UserRepository, Depends(get_repository)]) -> UserService:
    return UserService(repo)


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
) -> None:
    """Only the BFF may call: it sends the shared secret in ``X-Service-Token``.

    ``X-Actor-Uid`` is attribution and is only believed because of this check. The comparison is
    constant-time. Not applied to /health and /ready.
    """
    expected: str | None = request.app.state.service_token
    if expected is None:  # Settings built by hand without a token (tests)
        return
    if x_service_token is None or not hmac.compare_digest(
        x_service_token.encode(), expected.encode()
    ):
        raise ApiError(401, "unauthorized", "A valid service token is required")
