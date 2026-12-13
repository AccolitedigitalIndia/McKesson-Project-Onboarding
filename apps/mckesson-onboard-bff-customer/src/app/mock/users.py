"""The mock sign-in's users, kept in memory: who they are, their customer and their permissions.

LOCAL ONLY, not part of dev (the mock sign-in was removed in MPL-351). Active only with
SIGNIN_GATEWAY=mock and ENVIRONMENT=local; anywhere else every function here finds nobody, so the
database is the only directory.

A mock user needs no `onboard.user` row: the authorization interceptor gives them a fixed user id
(`user_uid`), their permission codes come from the permission matrix
(`mckesson_db.permission_matrix`, the same source the database is seeded from), and their customer
from `customerId` below. Anyone who is not a mock user (a Bearer token, a real Okta session) is
still looked up in the database.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from typing import Any

from app.auth import is_development_env
from app.data.customer_repo import CustomerLink
from mckesson_db.permission_matrix import ROLES

# The identities the mock gateway signs in. `sub` is user-<local part>, so demo@example.com is
# user-demo. `role` is the customer role in the permission matrix (primary or secondary).
IDENTITIES: list[dict[str, Any]] = [
    {
        "email": "demo@example.com",
        "name": "Demo User",
        "status": "ACTIVE",
        "customerId": "cust-midwest-health-alliance",
        "role": "primary",
    },
    {
        "email": "amit.patel@patelophthalmology.example",
        "name": "Dr. Amit Patel",
        "status": "ACTIVE",
        "customerId": "cust-patel-ophthalmology",
        "inviteToken": "dev-invite-existing",
        "role": "primary",
    },
    {"email": "unlinked.user@example.com", "name": "Unlinked Test User", "status": "ACTIVE"},
    {"email": "locked.user@example.com", "name": "Locked Test User", "status": "LOCKED_OUT"},
    {
        "email": "pending.invite@example.com",
        "name": "Jane Doe",
        "status": "PENDING",
        "customerId": "cust-riverside-care",
        "inviteToken": "dev-invite-pending",
        "role": "primary",
    },
    {
        "email": "expired.invite@example.com",
        "name": "Eli Expired",
        "status": "PENDING",
        "customerId": "cust-horizon-medical-supply",
        "inviteToken": "dev-invite-expired",
        "inviteExpired": True,
        "role": "primary",
    },
]

# Fixed ids, so a mock user is the same "row" across restarts. Never collides with a database
# uuid (those are random, version 4; these are version 5).
_UID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "urn:onboard:mock-user")
EXTERNAL = "external"
# Everyone is a member for now, as in the database lookup (onboard_users.DEFAULT_ROLE).
_LINK_ROLE = "member"


@dataclass(frozen=True)
class MockUser:
    email: str
    name: str
    customer_id: str | None
    role: str | None

    @property
    def uid(self) -> uuid.UUID:
        return uuid.uuid5(_UID_NAMESPACE, self.email)


def enabled() -> bool:
    return is_development_env() and os.getenv("SIGNIN_GATEWAY", "").strip().lower() == "mock"


def _all() -> dict[str, MockUser]:
    return {
        str(u["email"]).lower(): MockUser(
            email=str(u["email"]).lower(),
            name=str(u.get("name", "")),
            customer_id=u.get("customerId"),
            role=u.get("role"),
        )
        for u in IDENTITIES
    }


_USERS = _all()
_BY_UID = {u.uid: u for u in _USERS.values()}


def by_email(email: str | None) -> MockUser | None:
    """The mock user with this email, when the mock is on."""
    if not email or not enabled():
        return None
    return _USERS.get(email.strip().lower())


def by_uid(user_uid: uuid.UUID | None) -> MockUser | None:
    if user_uid is None or not enabled():
        return None
    return _BY_UID.get(user_uid)


def permission_codes(user: MockUser) -> frozenset[str]:
    """The user's codes from the permission matrix (empty without a role)."""
    return ROLES.get(user.role or "", frozenset())


def customer_link(user: MockUser) -> CustomerLink | None:
    """The user's customer, or None for a mock user with no customer."""
    if not user.customer_id:
        return None
    from app.data import customers_store

    customer = customers_store.get(user.customer_id)
    name = customer.business_info.legal_name if customer else user.customer_id
    return CustomerLink(customer_code=user.customer_id, customer_name=name, role=_LINK_ROLE)
