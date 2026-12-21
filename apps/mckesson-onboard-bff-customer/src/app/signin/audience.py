"""Staff or customer: who is this address?

In production staff and customers share the Okta org's email domain, so the staff-domain list
alone cannot tell them apart. `onboard.user` can: `internal` is staff, `external` is a customer
contact. The domain list (`STAFF_EMAIL_DOMAINS`) is the fallback for an address the database does
not know, or cannot be asked about.
"""

from __future__ import annotations

from app.data import onboard_users
from app.signin.config import EnumerationMode, SigninConfig


async def is_staff_signin(
    config: SigninConfig, email: str, *, refuse_when_unknown: bool = False
) -> bool:
    """True if this address belongs to the staff app's sign-in, False if it is a customer's.

    When the database was asked and could not answer, the domain list decides, unless
    ``refuse_when_unknown``: then the address counts as staff (the caller refuses it), so a
    database outage never lets an unverified identity through the one step that rejects staff.
    That flag is set only after authentication (sign-in completion), where nothing is left to
    hide: the missing staff sign-in URL and generic-mode masking, which only decide where to
    redirect or what an anonymous caller may learn, do not apply.
    """
    if not config.staff_signin_url and not refuse_when_unknown:
        return False  # nowhere to send staff (a redirect decision; completion still refuses)
    kind = await onboard_users.user_kind(email)
    if kind == "unknown":
        return True if refuse_when_unknown else config.is_staff_email(email)
    if kind == "internal":
        if refuse_when_unknown:
            return True
        # Generic mode never reveals whether an account exists: only the domain list may say
        # "staff" there, so a stranger cannot learn that an address on another domain is staff.
        if config.enumeration_mode is EnumerationMode.GENERIC:
            return config.is_staff_email(email)
        return True
    if kind == "external":
        return False
    return config.is_staff_email(email)
