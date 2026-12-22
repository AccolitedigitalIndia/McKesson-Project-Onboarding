"""Request dependencies: the service per request, and who is acting.

Who may call at all is ``onboard_rules.guard`` (a service key). Who the call is made FOR is the
signed-in person the calling service names in ``X-Actor-Uid`` (a user uid, never a name or a role).
The service believes it only because the call carries a valid key, and then reads that person's
permission codes from the database on every call (``mckesson_db.access.load_permission_codes``): a
role an administrator removes stops working at once. No actor is a 400, an unknown or disabled
user or a missing permission a 403, a failed lookup a 503 (never an allow).
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request
from mckesson_db.access import load_permission_codes
from mckesson_db.constants import UserStatus, UserType
from mckesson_db.models import User
from mckesson_logging import AccessDenied, get_logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import access_sessions, get_session
from .errors import BadRequest, Unavailable
from .service import RuleService

log = get_logger(__name__)

ACTOR_HEADER = "X-Actor-Uid"
LOOKUP_TIMEOUT_SECONDS = 3.0


@dataclass(frozen=True)
class Actor:
    """The signed-in person a call is made for. ``uid`` is their onboard.user uid."""

    uid: uuid.UUID


@dataclass(frozen=True)
class ActorAccess:
    """What the database says about an actor now: whether they are an active staff user at all,
    and the permission codes they hold."""

    active: bool
    codes: frozenset[str]


PermissionLoader = Callable[[uuid.UUID], Awaitable[ActorAccess]]


async def load_actor_access(user_uid: uuid.UUID) -> ActorAccess:
    """The default loader. An actor with no active internal ``onboard.user`` row is unknown: it is
    refused, never mapped to the system user."""
    async with access_sessions()() as session:
        status = await session.scalar(
            select(User.status).where(User.uid == user_uid, User.user_type == UserType.INTERNAL)
        )
        if status != UserStatus.ACTIVE:
            return ActorAccess(active=False, codes=frozenset())
        return ActorAccess(
            active=True, codes=await load_permission_codes(session, user_uid, UserType.INTERNAL)
        )


def get_service(session: Annotated[Session, Depends(get_session)]) -> RuleService:
    return RuleService(session)


def needs_any(*codes: str) -> Callable[..., Awaitable[Actor]]:
    """A route dependency: the call must be made for an active staff user who holds one of
    ``codes``."""
    if not codes:
        raise ValueError("needs_any needs at least one permission code")

    async def check(request: Request, x_actor_uid: Annotated[str | None, Header()] = None) -> Actor:
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        if x_actor_uid is None:
            raise BadRequest(f"{ACTOR_HEADER} is required")
        try:
            uid = uuid.UUID(x_actor_uid)
        except ValueError:
            raise BadRequest(f"{ACTOR_HEADER} must be a user id") from None
        loader: PermissionLoader = request.app.state.permission_loader
        started = time.monotonic()
        try:
            async with asyncio.timeout(LOOKUP_TIMEOUT_SECONDS):
                access = await loader(uid)
        except Exception as exc:  # fail closed on anything, a timeout included
            log.error(
                "permission_lookup_failed",
                reason="store_unavailable",
                error=type(exc).__name__,
                duration_ms=round((time.monotonic() - started) * 1000, 2),
                user_id=str(uid),
                route=route,
            )
            raise Unavailable("Service unavailable") from exc
        if not access.active:
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="unknown_actor",
                user_id=str(uid),
                route=route,
            )
            raise AccessDenied(logged=True)
        if not access.codes.intersection(codes):
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="missing_permission",
                needs="any",
                required=sorted(codes),
                user_id=str(uid),
                route=route,
            )
            raise AccessDenied(logged=True)
        return Actor(uid)

    return check
