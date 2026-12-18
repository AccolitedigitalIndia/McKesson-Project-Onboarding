from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import Depends, Header, Request
from mckesson_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import ApiError
from app.repository import CaseRepository
from app.service import CaseService

log = get_logger(__name__)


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

    Every key is compared in constant time, with no early exit, so the time taken says nothing
    about which key was close. Not applied to /health and /ready.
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
