"""Staff authorization: application access, then role, then per-page role.

Three layers, matching the staff screens:
  1. Application access: the user must be in one of STAFF_ACCESS_GROUPS,
     otherwise 1.6 "You don't have access to McKesson OnBoard".
  2. Role: at least one of their groups must map to a role through
     STAFF_ROLE_GROUPS, otherwise 1.7 "Your role is being set up".
  3. Page/API: a route can require specific roles, otherwise 1.8
     "You don't have access to this page" (HTTP 403).

Where account type and roles come from is not decided yet (Okta groups or a
profile attribute). Today they are read from the session's groups, which come
from the ID token's `groups` claim; the mapping is configuration only, so a
different source changes config, not this module. All group names are TBC.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from app.route_audit import authorizing
from auth_core.session_login import ConfigError, CurrentSession, Session
from fastapi import Depends, HTTPException


class AccessStatus(StrEnum):
    GRANTED = "granted"
    NO_APP_ACCESS = "no_app_access"
    ROLE_PENDING = "role_pending"


@dataclass(frozen=True)
class StaffAccessConfig:
    access_groups: frozenset[str] = field(default_factory=frozenset)
    # Okta group -> OnBoard role name.
    role_groups: dict[str, str] = field(default_factory=dict)


def _split(raw: str) -> list[str]:
    return [p.strip() for p in raw.split(",") if p.strip()]


def load_staff_access_config() -> StaffAccessConfig:
    """STAFF_ACCESS_GROUPS="a,b"; STAFF_ROLE_GROUPS="GroupA:admin,GroupB:specialist"."""
    roles: dict[str, str] = {}
    for pair in _split(os.getenv("STAFF_ROLE_GROUPS", "")):
        group, sep, role = pair.partition(":")
        if not sep or not group.strip() or not role.strip():
            raise ConfigError(f"STAFF_ROLE_GROUPS entry '{pair}' must look like Group:role")
        roles[group.strip()] = role.strip()
    return StaffAccessConfig(
        access_groups=frozenset(_split(os.getenv("STAFF_ACCESS_GROUPS", ""))),
        role_groups=roles,
    )


@dataclass(frozen=True)
class StaffAccess:
    status: AccessStatus
    roles: tuple[str, ...]


def evaluate(groups: list[str], config: StaffAccessConfig) -> StaffAccess:
    member_of = set(groups)
    # No access group configured means nobody gets in (fail closed).
    if not config.access_groups or not (member_of & config.access_groups):
        return StaffAccess(AccessStatus.NO_APP_ACCESS, ())
    roles = tuple(sorted({role for g, role in config.role_groups.items() if g in member_of}))
    if not roles:
        return StaffAccess(AccessStatus.ROLE_PENDING, ())
    return StaffAccess(AccessStatus.GRANTED, roles)


def access_for(session: Session) -> StaffAccess:
    return evaluate(session.groups, load_staff_access_config())


def require_role(*allowed: str) -> Callable[[Session], Session]:
    """Dependency: 403 unless the caller has app access, a role, and one of `allowed`.

    The 403 detail says which layer failed so the web app can show 1.6/1.7/1.8.
    """

    def check(session: CurrentSession) -> Session:
        access = access_for(session)
        if access.status is not AccessStatus.GRANTED:
            raise HTTPException(status_code=403, detail=access.status.value)
        if allowed and not set(allowed) & set(access.roles):
            raise HTTPException(status_code=403, detail="role_not_permitted")
        return session

    return authorizing(check)


RequireStaff = Depends(require_role())
