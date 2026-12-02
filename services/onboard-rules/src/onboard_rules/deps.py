"""Request dependencies: service per request, and the caller's identity.

PLACEHOLDER AUTH: the caller is identified by headers (X-Actor = the user's email, X-Actor-Role).
The email must match an active user in onboard."user"; that row is who the change is recorded
against. This is where real authentication (a validated token from the BFF / identity provider)
will plug in. Routes only depend on `Actor`, so nothing else changes when it does.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from .db import get_session
from .errors import Forbidden, Unauthorized
from .service import RuleService
from .users import Actor, find_user_by_email

ROLES = ("author", "reviewer")


def get_service(session: Annotated[Session, Depends(get_session)]) -> RuleService:
    return RuleService(session)


def get_actor(
    session: Annotated[Session, Depends(get_session)],
    x_actor: Annotated[str | None, Header()] = None,
    x_actor_role: Annotated[str, Header()] = "author",
) -> Actor:
    if not x_actor or not x_actor.strip():
        raise Unauthorized(
            "Missing X-Actor header: give the email of the user making this request."
        )
    role = x_actor_role.strip().lower()
    if role not in ROLES:
        raise Forbidden(f"X-Actor-Role must be one of {', '.join(ROLES)}.")
    user = find_user_by_email(session, x_actor)
    if user is None:
        raise Unauthorized("X-Actor does not match an active user.")
    return Actor(uid=user.uid, name=user.display_name, role=role)


def require_reviewer(actor: Annotated[Actor, Depends(get_actor)]) -> Actor:
    if actor.role != "reviewer":
        raise Forbidden("Only reviewers can approve, reject or publish a change.")
    return actor
