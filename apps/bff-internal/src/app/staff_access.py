"""Staff authorization: application access, then role, then per-page role.

Three layers, matching the staff screens:
  1. Application access: the user must be in one of STAFF_ACCESS_GROUPS,
     otherwise 1.6 "You don't have access to McKesson OnBoard".
  2. Role: at least one of their groups must map to a role through
     STAFF_ROLE_GROUPS, otherwise 1.7 "Your role is being set up".
  3. Page/API: a route can require specific roles, otherwise 1.8
     "You don't have access to this page" (HTTP 403).

Roles are the McKesson staff roles in `shared_api.StaffRole` (one key each, shared
with the web app and the portal's `auth_group` names). They are read from the
session's groups, which come from the ID token's `groups` claim, through
STAFF_ROLE_GROUPS; the mapping is configuration only, so a different source
changes config, not this module. All Okta group names are TBC with McKesson.

A staff member may hold several roles; `primary_role` (the first in
`STAFF_ROLE_ORDER`) is the one whose dashboard they land on. Roles do not
inherit from each other here: what a role may do is the portal's permission
matrix.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field

from auth_core.session_login import ConfigError, CurrentSession, Session
from fastapi import Depends, HTTPException
from onboard_logging import get_logger
from shared_api import STAFF_ROLE_ORDER, StaffRole, primary_staff_role
from shared_api import StaffAccessStatus as AccessStatus

log = get_logger(__name__)

__all__ = [
    "AccessStatus",
    "RequireStaff",
    "StaffAccess",
    "StaffAccessConfig",
    "access_for",
    "evaluate",
    "load_staff_access_config",
    "require_role",
]


@dataclass(frozen=True)
class StaffAccessConfig:
    access_groups: frozenset[str] = field(default_factory=frozenset)
    # Okta group -> OnBoard role.
    role_groups: dict[str, StaffRole] = field(default_factory=dict)


def _split(raw: str) -> list[str]:
    return [p.strip() for p in raw.split(",") if p.strip()]


def load_staff_access_config() -> StaffAccessConfig:
    """STAFF_ACCESS_GROUPS="a,b"; STAFF_ROLE_GROUPS="GroupA:admin,GroupB:onboarding_specialist".

    Every role must be a `StaffRole` key, so a typo stops the start-up instead of silently
    leaving people on 1.7.
    """
    roles: dict[str, StaffRole] = {}
    for pair in _split(os.getenv("STAFF_ROLE_GROUPS", "")):
        group, sep, role = pair.partition(":")
        if not sep or not group.strip() or not role.strip():
            raise ConfigError(f"STAFF_ROLE_GROUPS entry '{pair}' must look like Group:role")
        try:
            roles[group.strip()] = StaffRole(role.strip())
        except ValueError:
            known = ", ".join(r.value for r in StaffRole)
            raise ConfigError(
                f"STAFF_ROLE_GROUPS role '{role.strip()}' is not one of: {known}"
            ) from None
    return StaffAccessConfig(
        access_groups=frozenset(_split(os.getenv("STAFF_ACCESS_GROUPS", ""))),
        role_groups=roles,
    )


@dataclass(frozen=True)
class StaffAccess:
    status: AccessStatus
    # In STAFF_ROLE_ORDER.
    roles: tuple[StaffRole, ...]

    @property
    def primary_role(self) -> StaffRole | None:
        return primary_staff_role(self.roles)


def evaluate(groups: list[str], config: StaffAccessConfig) -> StaffAccess:
    member_of = set(groups)
    # No access group configured means nobody gets in (fail closed).
    if not config.access_groups or not (member_of & config.access_groups):
        return StaffAccess(AccessStatus.no_app_access, ())
    held = {role for g, role in config.role_groups.items() if g in member_of}
    roles = tuple(role for role in STAFF_ROLE_ORDER if role in held)
    if not roles:
        return StaffAccess(AccessStatus.role_pending, ())
    return StaffAccess(AccessStatus.granted, roles)


def access_for(session: Session) -> StaffAccess:
    return evaluate(session.groups, load_staff_access_config())


def require_role(*allowed: StaffRole) -> Callable[[Session], Session]:
    """Dependency: 403 unless the caller has app access, a role, and one of `allowed`.

    The 403 detail says which layer failed so the web app can show 1.6/1.7/1.8.
    """

    def check(session: CurrentSession) -> Session:
        access = access_for(session)
        if access.status is not AccessStatus.granted:
            log.warning("staff_access_denied", idp_user_id=session.sub, reason=access.status.value)
            raise HTTPException(status_code=403, detail=access.status.value)
        if allowed and not set(allowed) & set(access.roles):
            log.warning(
                "staff_access_denied",
                idp_user_id=session.sub,
                reason="role_not_permitted",
                roles=[r.value for r in access.roles],
                required=[r.value for r in allowed],
            )
            raise HTTPException(status_code=403, detail="role_not_permitted")
        return session

    return check


RequireStaff = Depends(require_role())
