"""The contact email check (Step 1, before the release): a well-formed business email address.

When Sales answers "Release", the case is not released at once: the contact's email is checked
first (flow v2.1, ``s1_mail``). The answer is raised as ``adapters.contact_email.checked`` and
recorded in ``contact_email_check``; the workflow's facts read it:

* ``valid``: a well-formed address at a business domain. The case is released.
* ``invalid``: not an email address.
* ``free_domain``: a free provider (gmail.com ...), not a business address.

Anything but ``valid`` stops the release; the reason is in the result, so Sales sees it.

This is plain validation, not a rule: the shape is checked in code and the free providers are the
``FREE_EMAIL_DOMAINS`` constant below. Nothing is read from a service or the database, so the check
cannot fail for any reason but the address itself. (A duplicate check against other customers is
not part of this release.)

Nothing here logs the address: ids and the outcome only (ADR-0005).
"""

from __future__ import annotations

import re
from typing import Any, Literal

from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field

from app.adapters.base import AdapterContext, AdapterOperation, AdapterResult

log = get_logger(__name__)

# Free providers: an address here is a person's own mailbox, not the customer's business.
FREE_EMAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "ymail.com",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "msn.com",
        "aol.com",
        "icloud.com",
        "me.com",
        "mail.com",
        "gmx.com",
        "proton.me",
        "protonmail.com",
        "zoho.com",
    }
)

REASONS = {
    "invalid": "The address is not a valid email address",
    "free_domain": "The address is at a free email provider, not a business address",
}

# RFC 5321 limits: 254 characters in all, 64 before the @.
_MAX_ADDRESS, _MAX_LOCAL, _MAX_LABEL = 254, 64, 63
# Printable characters allowed unquoted before the @ (RFC 5322 "atext"); dots only between them.
_LOCAL = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*")
_LABEL = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?")
_TLD = re.compile(r"[A-Za-z]{2,}")


def is_well_formed(address: str) -> bool:
    """One ``@``, a plain local part, and a dotted domain of valid labels ending in a letters-only
    top-level domain. Not a full RFC 5322 parser (no quoted names, no comments, no IP literals): a
    business address is plain. ASCII only: an internationalised address (IDN) is invalid."""
    if not address or len(address) > _MAX_ADDRESS or address.count("@") != 1:
        return False
    local, domain = address.split("@")
    if not local or len(local) > _MAX_LOCAL or not _LOCAL.fullmatch(local):
        return False
    labels = domain.split(".")
    if len(labels) < 2 or not _TLD.fullmatch(labels[-1]):
        return False
    return all(len(label) <= _MAX_LABEL and _LABEL.fullmatch(label) for label in labels)


EmailStatus = Literal["valid", "invalid", "free_domain"]


def check_email(email: str) -> EmailStatus:
    """The status of an address: ``valid``, ``invalid`` or ``free_domain``."""
    address = email.strip()
    if not is_well_formed(address):
        return "invalid"
    if address.rsplit("@", 1)[1].lower() in FREE_EMAIL_DOMAINS:
        return "free_domain"
    return "valid"


class EmailToCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=320)  # empty is allowed: it is answered "invalid", not refused


class ContactEmailCheck(AdapterOperation):
    key = "contact_email.check"
    inputs_model = EmailToCheck
    response_event = "adapters.contact_email.checked"
    result_field = "contact_email_check"
    mock = False  # a real check, in every mode
    inputs: EmailToCheck
    client: Any  # unused: the check needs no system

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        status = check_email(self.inputs.email)
        data: dict[str, Any] = {"status": status}
        if status != "valid":
            data["reason"] = REASONS[status]
        log.info(
            "contact_email_checked",
            onboarding_case_uid=str(ctx.onboarding_case_uid),
            outcome=status,
        )
        return AdapterResult(status, data, note=f"contact email: {status}")
