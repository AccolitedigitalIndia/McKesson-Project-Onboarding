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
    return _is_staff(config, email, kind, refuse_when_unknown=refuse_when_unknown)


# The `stage` logged when a finished customer sign-in is refused (see `completion_refusal`).
STAFF_IDENTITY = "staff_identity"
AUDIENCE_LOOKUP_FAILED = "audience_lookup_failed"


async def completion_refusal(config: SigninConfig, email: str) -> str | None:
    """Why a finished customer sign-in must be refused for this address, or None to let it in.

    Same decision as ``is_staff_signin(refuse_when_unknown=True)``, with the reason kept apart so
    a log never blames a staff identity for a database outage: ``staff_identity`` when this is
    staff (or an address the domain list names, with no row to say otherwise), and
    ``audience_lookup_failed`` when the database was asked and could not answer. The person is
    refused the same way in both cases. One database lookup, shared by both answers.
    """
    with onboard_users.authenticated_lookup():  # may use the slots reserved for completion
        kind = await onboard_users.user_kind(email)
    if kind == "unknown":
        return AUDIENCE_LOOKUP_FAILED
    if _is_staff(config, email, kind, refuse_when_unknown=True):
        return STAFF_IDENTITY
    return None


def _is_staff(
    config: SigninConfig,
    email: str,
    kind: str | None,
    *,
    refuse_when_unknown: bool,
) -> bool:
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
