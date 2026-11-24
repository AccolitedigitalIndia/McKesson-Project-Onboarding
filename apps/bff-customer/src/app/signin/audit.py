"""Audit events for the sign-in flow, plus the helpers they need.

Events go to the structured log under the "audit" logger with a stable event
name. Before sign-in completes the email is not trusted, so it is logged only
as a keyed fingerprint: HMAC-SHA256 with SIGNIN_AUDIT_HMAC_KEY, so the log
cannot be reversed with a list of guessed addresses. Without the key (local
dev) a random per-process key is used, so fingerprints only correlate within
one run. Passwords, codes and tokens are never passed to the logger.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from functools import lru_cache
from typing import Any

from app.logging import get_logger

_audit = get_logger("audit")


@lru_cache(maxsize=1)
def _fingerprint_key() -> bytes:
    configured = os.getenv("SIGNIN_AUDIT_HMAC_KEY", "")
    return configured.encode("utf-8") if configured else secrets.token_bytes(32)


def email_fingerprint(email: str) -> str:
    normalized = email.strip().lower().encode("utf-8")
    return hmac.new(_fingerprint_key(), normalized, hashlib.sha256).hexdigest()[:16]


def new_reference(prefix: str) -> str:
    """Support reference shown on the failure screen, e.g. MCK-AUTH-48213."""
    return f"{prefix}-{secrets.randbelow(90000) + 10000}"


def audit(event: str, **fields: Any) -> None:
    _audit.info(event, category="auth", **fields)


def mask_email(email: str) -> str:
    """j••••••@customerco.com — enough for the user to recognise their address."""
    local, _, domain = email.partition("@")
    if not local or not domain:
        return "••••••"
    return f"{local[0]}••••••@{domain}"
