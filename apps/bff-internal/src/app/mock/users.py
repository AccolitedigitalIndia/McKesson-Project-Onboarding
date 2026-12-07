"""The mock staff sign-in's people, kept in memory: who they are, their roles and permissions.

LOCAL ONLY (see `app.mock`). Active only with SIGNIN_GATEWAY=mock and ENVIRONMENT=local; anywhere
else every function here finds nobody, so the database is the only directory.

A mock staff member needs no `onboard.user` row: the interceptor gives them a fixed user id, and
their permission codes come from their roles in the permission matrix
(`mckesson_db.permission_matrix`, the same source the database is seeded from). Who ends up where:

* admin@mckesson.example: `portal.admin` (Command Center and Admin settings)
* specialist@mckesson.example: `onboarding.specialist` (Command Center, no Admin settings)
* one person per My Queue dashboard role (their own dashboard, no Admin settings). Their addresses
  are the staff of the mock cases (`app/cases/mock_cases.json`), so each sees their own cases:
  onboarding.lead@ (`onboarding.team_lead`), account.manager@ (`sales.account_manager`),
  underwriting@ (`credit.specialist`), gpo.specialist@ (`gpo.specialist`), mdm.specialist@
  (`mdm.specialist`), all at mckesson.example
* lead.and.specialist@mckesson.example: two roles (the dashboard's role switch)
* pending.role@mckesson.example: staff with no role ("Your role is being set up")
* no.access@mckesson.example: signs in, but is not staff ("You don't have permission ...")
* any other address: not a mock identity (the sign-in failure screen)
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from typing import Any

from auth_core.oidc import is_development_env
from mckesson_db.permission_matrix import ROLES

STAFF: list[dict[str, Any]] = [
    {"email": "admin@mckesson.example", "name": "Alex Admin", "roles": ["portal.admin"]},
    {
        "email": "specialist@mckesson.example",
        "name": "Sam Specialist",
        "roles": ["onboarding.specialist"],
    },
    # One person per My Queue dashboard role, with the staff addresses of the mock cases.
    {
        "email": "onboarding.lead@mckesson.example",
        "name": "Lee Lead",
        "roles": ["onboarding.team_lead"],
    },
    {
        "email": "account.manager@mckesson.example",
        "name": "Max Manager",
        "roles": ["sales.account_manager"],
    },
    {
        "email": "underwriting@mckesson.example",
        "name": "Uma Underwriter",
        "roles": ["credit.specialist"],
    },
    {"email": "gpo.specialist@mckesson.example", "name": "Gia GPO", "roles": ["gpo.specialist"]},
    {"email": "mdm.specialist@mckesson.example", "name": "Mo MDM", "roles": ["mdm.specialist"]},
    {
        "email": "lead.and.specialist@mckesson.example",
        "name": "Dana Dual",
        "roles": ["onboarding.team_lead", "onboarding.specialist"],
    },
    {"email": "pending.role@mckesson.example", "name": "Pat Pending", "roles": []},
    # Not an OnBoard staff member: the interceptor refuses them (no staff row).
    {"email": "no.access@mckesson.example", "name": "Noa NoAccess", "staff": False},
]

# Fixed ids, so a mock staff member is the same "row" across restarts. Never collides with a
# database uuid (those are random, version 4; these are version 5).
_UID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "urn:onboard:mock-staff")


@dataclass(frozen=True)
class MockStaff:
    email: str
    name: str
    roles: tuple[str, ...]
    is_staff: bool

    @property
    def uid(self) -> uuid.UUID:
        return uuid.uuid5(_UID_NAMESPACE, self.email)

    @property
    def sub(self) -> str:
        return f"staff-{self.email.split('@')[0]}"


def enabled() -> bool:
    return is_development_env() and os.getenv("SIGNIN_GATEWAY", "").strip().lower() == "mock"


_PEOPLE = {
    str(p["email"]).lower(): MockStaff(
        email=str(p["email"]).lower(),
        name=str(p.get("name", "")),
        roles=tuple(p.get("roles", ())),
        is_staff=bool(p.get("staff", True)),
    )
    for p in STAFF
}
_BY_UID = {p.uid: p for p in _PEOPLE.values() if p.is_staff}


def identity(email: str | None) -> MockStaff | None:
    """Anyone the mock sign-in knows (staff or not), when the mock is on."""
    if not email or not enabled():
        return None
    return _PEOPLE.get(email.strip().lower())


def by_email(email: str | None) -> MockStaff | None:
    """A mock staff member (what the database's internal user row would be)."""
    person = identity(email)
    return person if person is not None and person.is_staff else None


def by_uid(user_uid: uuid.UUID | None) -> MockStaff | None:
    if user_uid is None or not enabled():
        return None
    return _BY_UID.get(user_uid)


def permission_codes(person: MockStaff) -> frozenset[str]:
    """The codes of all their roles in the permission matrix (empty with no role)."""
    codes: set[str] = set()
    for role in person.roles:
        codes |= ROLES.get(role, frozenset())
    return frozenset(codes)
