"""Request dependencies: service per request, and the caller's identity.

PLACEHOLDER AUTH: the caller is identified by headers (X-Actor, X-Actor-Role). This is where
real authentication (a validated token from the BFF / identity provider) will plug in. Routes
only depend on `Actor`, so nothing else changes when it does.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from .db import get_session
from .errors import Forbidden, Unauthorized
from .service import RuleService

ROLES = ("author", "reviewer")


@dataclass(frozen=True)
class Actor:
    name: str
    role: str


def get_service(session: Annotated[Session, Depends(get_session)]) -> RuleService:
    return RuleService(session)


def get_actor(x_actor: Annotated[str | None, Header()] = None,
              x_actor_role: Annotated[str, Header()] = "author") -> Actor:
    if not x_actor or not x_actor.strip():
        raise Unauthorized("Missing X-Actor header: say who is making this request.")
    role = x_actor_role.strip().lower()
    if role not in ROLES:
        raise Forbidden(f"X-Actor-Role must be one of {', '.join(ROLES)}.")
    return Actor(x_actor.strip(), role)


def require_reviewer(actor: Annotated[Actor, Depends(get_actor)]) -> Actor:
    if actor.role != "reviewer":
        raise Forbidden("Only reviewers can approve or reject a change.")
    return actor
