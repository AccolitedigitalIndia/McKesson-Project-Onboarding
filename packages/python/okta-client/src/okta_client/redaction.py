"""Secret masking shared by everything that records an Okta exchange.

Used by the cold-storage archive (`exchange_archive`) and by the invitation-service demo print.
A header name or JSON key is a secret when it contains one of `_SECRET_PARTS` (case-insensitive,
ignoring `-` and `_`). Its value is replaced with `***`; everything else is kept as is.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

MASK = "***"

_SECRET_PARTS = (
    "authorization",
    "cookie",
    "token",
    "secret",
    "password",
    "activationurl",
    "apikey",
    "answer",  # recovery-question answers
)


def is_secret(name: str) -> bool:
    lowered = name.lower().replace("-", "").replace("_", "")
    return any(part in lowered for part in _SECRET_PARTS)


def mask_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {k: (MASK if is_secret(k) else v) for k, v in headers.items()}


def mask_json(value: Any) -> Any:
    """A copy of `value` with every secret-looking field replaced by `***`."""
    if isinstance(value, dict):
        return {k: (MASK if is_secret(str(k)) else mask_json(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_json(v) for v in value]
    return value
