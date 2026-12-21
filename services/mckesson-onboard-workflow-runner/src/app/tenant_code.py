"""The code of a customer tenant, made from the opportunity: the same opportunity, the same tenant.

``onboard.tenant.tenant_code`` is unique and must match ``^[A-Z][A-Z0-9_]{1,24}$``. Every
onboarding has its own tenant, so the code has to be different for each opportunity and the same
when an event is sent again. The readable part is the start of the opportunity id; the hash of the
whole id, which is what makes it unique, ends it. Two ids that differ only in punctuation
(``006-4411`` and ``006_4411``) get different codes.
"""

from __future__ import annotations

import hashlib
import re

PREFIX = "OPP_"
READABLE = 12  # characters of the id that are kept: 4 + 12 + 1 + 8 = 25, the longest code allowed
_VALID = re.compile(r"^[A-Z][A-Z0-9_]{1,24}$")
# The shape ``tenant_code_for`` makes from an id with letters or digits: OPP_ + a readable part of
# 1 to 12 characters (words of A-Z0-9 joined by single underscores, none at either end) + _ + 8 hex
# digits. The digest-only form (``OPP_`` + 8 hex digits) is made only from an id with no letter or
# digit at all, which no Salesforce id is, so it is NOT reserved: ``OPP_20260101`` and
# ``OPP_DEADBEEF`` stay free for a sender to choose.
_DERIVED = re.compile(
    rf"^{PREFIX}(?=[A-Z0-9_]{{1,{READABLE}}}_[0-9A-F]{{8}}$)"
    r"[A-Z0-9]+(?:_[A-Z0-9]+)*_[0-9A-F]{8}$"
)


def tenant_code_for(opportunity_id: str) -> str:
    readable = re.sub(r"[^A-Z0-9]+", "_", opportunity_id.upper()).strip("_")[:READABLE].rstrip("_")
    digest = hashlib.sha256(opportunity_id.encode("utf-8")).hexdigest()[:8].upper()
    code = f"{PREFIX}{readable}_{digest}" if readable else f"{PREFIX}{digest}"
    assert _VALID.fullmatch(code), code
    return code


def looks_derived(code: str) -> bool:
    """True if the code has the shape ``tenant_code_for`` makes. Such a code names one opportunity,
    so only that opportunity's own event may use it: a sender must not choose another's."""
    return _DERIVED.fullmatch(code) is not None
