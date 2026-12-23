"""Support references shown on sign-in failure screens (e.g. MCK-AUTH-48213).

A reference may carry a short, opaque reason code between the prefix and the number
(``MCK-AUTH-R01-48213``). The code means nothing to the person who reads it out; support maps it to
a cause (``R01``: the staff member holds no role). The log line carries the same reference and the
reason in words, so the code is never the only record.
"""

from __future__ import annotations

import os
import secrets

# A staff sign-in refused because the person holds no role.
NO_ROLE_TAG = "R01"


def new_reference(tag: str | None = None) -> str:
    prefix = os.getenv("SIGNIN_REFERENCE_PREFIX") or "MCK-AUTH"
    middle = f"-{tag}" if tag else ""
    return f"{prefix}{middle}-{secrets.randbelow(90000) + 10000}"
