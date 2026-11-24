"""Decide which sign-in a user belongs to from their email domain.

This is a convenience for the single shared sign-in page, not an access check:
authorization still comes from Okta groups (staff) and the customer link in the
database (customers). Anything not on the staff-domain list is a customer,
since customer domains are open-ended.
"""

from __future__ import annotations

import os
from typing import Literal

Audience = Literal["staff", "customer"]

DEFAULT_STAFF_DOMAINS = "mckesson.com"


def staff_domains_from_env() -> frozenset[str]:
    """Staff email domains from STAFF_EMAIL_DOMAINS (comma separated; default mckesson.com)."""
    raw = os.getenv("STAFF_EMAIL_DOMAINS") or DEFAULT_STAFF_DOMAINS
    return frozenset(d.strip().lower().lstrip("@") for d in raw.split(",") if d.strip())


def email_domain(email: str) -> str:
    """The lowercased domain of `email`. Raises ValueError if it is not a plausible address."""
    value = email.strip().lower()
    local, at, domain = value.rpartition("@")
    if not at or not local or not domain or "." not in domain or " " in value:
        raise ValueError("not a valid email address")
    return domain


def route_for_email(email: str, staff_domains: frozenset[str]) -> Audience:
    """`staff` if the email's domain is exactly one of `staff_domains`, else `customer`.

    Exact match only: `mckesson.com` does not match `sub.mckesson.com` or
    `mckesson.com.evil.io`. Add subsidiaries to the list instead.
    """
    return "staff" if email_domain(email) in staff_domains else "customer"
