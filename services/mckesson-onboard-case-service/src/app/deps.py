from __future__ import annotations

import asyncio
import hmac
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Header, Request
from mckesson_db.access import load_permission_codes
from mckesson_db.constants import UserType
from mckesson_logging import AccessDenied, get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import ApiError
from app.onboarding_settings_repository import OnboardingSettingsRepository
from app.onboarding_settings_service import OnboardingSettingsService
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


def get_onboarding_settings_service(
    request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> OnboardingSettingsService:
    return OnboardingSettingsService(
        OnboardingSettingsRepository(session),
        max_lookup_budget_seconds=request.app.state.max_lookup_budget_seconds,
        now=request.app.state.clock,
    )


# ------------------------------------------------------------------------- who is acting
ACTOR_HEADER = "X-Actor-Uid"
# The ``detail`` of the 403 for a person who lacks the permission. bff-internal reads it to tell
# it from the refusal of its own service key (``routes/onboarding_settings.py`` there).
ACTOR_NOT_PERMITTED = "actor_not_permitted"
PERMISSION_LOOKUP_TIMEOUT_SECONDS = 3.0

PermissionLoader = Callable[[AsyncSession, uuid.UUID], Awaitable[frozenset[str]]]


async def staff_permissions(session: AsyncSession, user_uid: uuid.UUID) -> frozenset[str]:
    """What the person may do now, read from the database on this call (never from a token)."""
    return await load_permission_codes(session, user_uid, UserType.INTERNAL)


def needs_any(*codes: str) -> Callable[..., Awaitable[uuid.UUID]]:
    """A route dependency: the call must be made for a person who holds one of ``codes``.

    The staff BFF has checked the permission and sends the person's uid in ``X-Actor-Uid``; this
    service believes it only because the call carries the ``bff-internal`` key (the route admits no
    other service), and reads the permission from the database again on every call, so a role an
    administrator removes stops working at once. No actor is a 400, a malformed one a 400, no
    permission a 403, a store failure a 503 (never an allow). Returns the actor's uid: every write
    is attributed to it.
    """
    if not codes:
        raise ValueError("needs_any needs at least one permission code")

    async def check(
        request: Request,
        session: Annotated[AsyncSession, Depends(get_session)],
        x_actor_uid: Annotated[str | None, Header()] = None,
    ) -> uuid.UUID:
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        if x_actor_uid is None:
            raise ApiError(400, "actor_required", f"{ACTOR_HEADER} is required")
        try:
            uid = uuid.UUID(x_actor_uid)
        except ValueError:
            raise ApiError(400, "actor_invalid", f"{ACTOR_HEADER} must be a user id") from None
        loader: PermissionLoader = request.app.state.permission_loader
        started = time.monotonic()
        try:
            async with asyncio.timeout(PERMISSION_LOOKUP_TIMEOUT_SECONDS):
                granted = await loader(session, uid)
        except Exception as exc:  # fail closed on anything, a timeout included
            log.error(
                "permission_lookup_failed",
                reason="store_unavailable",
                error=type(exc).__name__,
                duration_ms=round((time.monotonic() - started) * 1000, 2),
                user_id=str(uid),
                route=route,
            )
            raise ApiError(503, "permission_lookup_failed", "Service unavailable") from exc
        if not granted.intersection(codes):
            log.info(
                "access_denied",
                outcome="denied",
                reason="missing_permission",
                needs="any",
                required=sorted(codes),
                user_id=str(uid),
                route=route,
            )
            # a stable detail, so the staff API can tell this (the person lacks the permission) from
            # the interceptor refusing the calling service's key (detail "Forbidden")
            raise AccessDenied(ACTOR_NOT_PERMITTED, reason="missing_permission", logged=True)
        return uid

    return check
