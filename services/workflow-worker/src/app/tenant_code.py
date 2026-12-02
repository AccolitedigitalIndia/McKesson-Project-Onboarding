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


def tenant_code_for(opportunity_id: str) -> str:
    readable = re.sub(r"[^A-Z0-9]+", "_", opportunity_id.upper()).strip("_")[:READABLE].rstrip("_")
    digest = hashlib.sha256(opportunity_id.encode("utf-8")).hexdigest()[:8].upper()
    code = f"{PREFIX}{readable}_{digest}" if readable else f"{PREFIX}{digest}"
    assert _VALID.fullmatch(code), code
    return code
