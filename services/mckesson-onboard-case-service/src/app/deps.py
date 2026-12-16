from __future__ import annotations

import hmac
import logging
import uuid
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import ApiError
from app.repository import CaseRepository
from app.service import CaseService

logger = logging.getLogger("case_service")


def get_actor_uid(x_actor_uid: Annotated[uuid.UUID | None, Header()] = None) -> uuid.UUID | None:
    """Who is making the change, for created_by / updated_by.

    Attribution only, not authentication: the service is internal-only and never exposed. Absent
    means NULL. To be replaced by the caller's real identity when authentication is added.
    """
    return x_actor_uid


def get_case_repository(session: Annotated[AsyncSession, Depends(get_session)]) -> CaseRepository:
    return CaseRepository(session)


def get_case_service(
    repo: Annotated[CaseRepository, Depends(get_case_repository)],
) -> CaseService:
    return CaseService(repo)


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
        logger.error("service_token_unconfigured route=%s", route)  # the setting, never a value
        raise ApiError(401, "unauthorized", "A valid service token is required")
    presented = (x_service_token or "").encode()
    caller: str | None = None
    for name, key in expected.items():
        if hmac.compare_digest(presented, key.encode()) and x_service_token is not None:
            caller = name
    if caller is None:
        raise ApiError(401, "unauthorized", "A valid service token is required")
    return caller
