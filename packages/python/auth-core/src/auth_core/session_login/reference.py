"""Support references shown on sign-in failure screens (e.g. MCK-AUTH-48213)."""

from __future__ import annotations

import os
import secrets


def new_reference() -> str:
    prefix = os.getenv("SIGNIN_REFERENCE_PREFIX") or "MCK-AUTH"
    return f"{prefix}-{secrets.randbelow(90000) + 10000}"
