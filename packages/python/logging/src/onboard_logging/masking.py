"""PII / secret masking for log events and spans (ADR-0005, AC5).

Layers, all applied to every structlog event (and to every span before export):

- **Keys**: a value whose key is in ``REDACT_KEYS`` (or matches a sensitive suffix/substring such as
  ``*_email`` or ``*password*``) is replaced wholesale with ``[REDACTED]``.
- **Values**: free-text strings (messages, exception text, URLs) are scanned for secret and PII
  patterns and masked: credentials in connection strings, ``Bearer``/JWT/``sk-`` tokens,
  ``password=...`` pairs, partially-masked email, phone, SSN, EIN and DEA values, and the
  identifier in a broker lookup path (``/brokers/credit/<tax id>`` and its siblings).
- **Objects**: anything that is not a plain scalar/dict/list/tuple (exceptions, models, URLs, sets)
  is converted with ``str()`` and masked, so ``log.error("x", error=exc)`` cannot leak.

Default policy is "do not log PII"; this module is the safety net, not permission to log it.

Known gaps (pattern-based, by design): bare unseparated digit runs (9/10-digit SSN, NPI, phone) are
NOT masked because they cannot be told apart from ids and epoch-second timestamps; names and other
free-form PII inside exception text are not detected. Strings longer than ``MAX_SCAN_CHARS`` are
truncated before scanning so a single oversized value cannot stall the event loop.
"""

from __future__ import annotations

import re
from typing import Any, cast

REDACTED = "[REDACTED]"

# Strings beyond this are truncated before regex scanning (bounds worst-case masking time).
MAX_SCAN_CHARS = 65_536

REDACT_KEYS = frozenset(
    {
        # credentials
        "password",
        "passwd",
        "secret",
        "client_secret",
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "jwt",
        "bearer",
        "authorization",
        "cookie",
        "set_cookie",
        "x_api_key",
        "api_key",
        "anthropic_api_key",
        "private_key",
        "credit_card",
        "otp",
        # personal / regulated identifiers
        "ssn",
        "email",
        "phone",
        "phone_number",
        "first_name",
        "last_name",
        "full_name",
        "contact_name",
        "patient_name",
        "business_name",
        "legal_name",
        "practice_name",
        "company_name",
        "customer_name",
        "doctor_name",
        "dr_name",
        "display_name",
        "okta_login",
        "owner_name",
        "address",
        "street",
        "dob",
        "date_of_birth",
        "npi",
        "dea",
        "dea_number",
        "license_number",
        "tax_id",
        "taxid",
        "tax_identification_number",
        "ein",
    }
)

# Keys ending in these are redacted too (`contact_email`, `access_token`, ...). Deliberately NOT a
# generic `_name` or `token` match: `func_name` and LLM `input_tokens` counts are legitimate fields.
_REDACT_SUFFIXES = (
    "_email",
    "_phone",
    "_phone_number",
    "_ssn",
    "_npi",
    "_dea",
    "_tax_id",
    "_ein",
    "_token",
    "_secret",
    "_password",
    "_api_key",
)
_REDACT_SUBSTRINGS = ("password", "passwd", "secret", "authorization", "cookie")

# --- value patterns. Quantifiers are bounded so matching stays linear in the input size. ---------
_DSN_RE = re.compile(r"(://)[^/\s:@]{0,128}:[^/\s@]{0,256}@")
_BEARER_RE = re.compile(r"\b(Bearer)\s+[A-Za-z0-9._~+/=-]{8,512}", re.IGNORECASE)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{5,2048}\.[A-Za-z0-9_-]{5,2048}\.[A-Za-z0-9_-]{0,2048}")
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{16,256}")
_KV_SECRET_RE = re.compile(
    r"\b(password|passwd|pwd|secret|token|api[_-]?key)(\s*[=:]\s*)[^\s,;&'\"]{1,256}",
    re.IGNORECASE,
)
_SSN_RE = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
# The "@" may be URL-encoded (%40) when an email travels in a query string, e.g. the access log
# line for GET /auth/login?login_hint=jane%40example.com.
_EMAIL_RE = re.compile(
    r"\b([A-Za-z0-9])[A-Za-z0-9._%+-]{0,63}(?:@|%40)([A-Za-z0-9])[A-Za-z0-9.-]{0,254}"
    r"(\.[A-Za-z]{2,24})\b"
)
_PHONE_RE = re.compile(r"(?<![\w.])(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]\d{4}(?!\d)")
_PHONE_LAST4_RE = re.compile(r"(\d{4})$")
_DEA_RE = re.compile(r"\b[A-Za-z]{2}\d{3}(\d{4})\b")
# An EIN (12-3456789). Bare 9/10-digit runs stay unmasked (see the module docstring).
_EIN_RE = re.compile(r"(?<![\w-])\d{2}-\d{7}(?![\w-])")
# The value of a broker lookup route: /brokers/credit/{tax_id}, /accreditation/{npi}, /dea/{number}.
# Those routes carry a tax id, NPI or DEA number in the path itself, so the path is masked wherever
# it is logged (the request context, uvicorn's access line).
_BROKER_PATH_RE = re.compile(r"(/brokers/(?:credit|accreditation|dea)/)[^/\s?#\"']+")


def _mask_phone(match: re.Match[str]) -> str:
    last4 = _PHONE_LAST4_RE.search(match.group(0))
    return f"***-***-{last4.group(1)}" if last4 else REDACTED


def mask_path(path: str) -> str:
    """A request path that is safe to log: the identifier of a broker lookup is redacted."""
    return _BROKER_PATH_RE.sub(lambda m: m.group(1) + REDACTED, path)


def mask_text(value: str) -> str:
    """Mask secret and PII patterns inside a free-text string."""
    truncated = len(value) - MAX_SCAN_CHARS
    if truncated > 0:
        value = value[:MAX_SCAN_CHARS]
    value = mask_path(value)
    value = _DSN_RE.sub(rf"\1{REDACTED}@", value)
    value = _BEARER_RE.sub(rf"\1 {REDACTED}", value)
    value = _JWT_RE.sub(REDACTED, value)
    value = _SK_RE.sub(REDACTED, value)
    value = _KV_SECRET_RE.sub(rf"\1\2{REDACTED}", value)
    value = _SSN_RE.sub(REDACTED, value)
    value = _EIN_RE.sub(REDACTED, value)
    value = _EMAIL_RE.sub(r"\1***@\2***\3", value)
    value = _PHONE_RE.sub(_mask_phone, value)
    value = _DEA_RE.sub(r"*****\1", value)
    return f"{value}...[TRUNCATED {truncated} chars]" if truncated > 0 else value


def _is_redact_key(key: Any) -> bool:
    if not isinstance(key, str):
        return False
    normalized = key.lower().replace("-", "_")
    return (
        normalized in REDACT_KEYS
        or normalized.endswith(_REDACT_SUFFIXES)
        or any(s in normalized for s in _REDACT_SUBSTRINGS)
    )


def scrub(value: Any) -> Any:
    """Recursively mask keys, string values and arbitrary objects (see module docstring)."""
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return {k: (REDACTED if _is_redact_key(k) else scrub(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(item) for item in value]
    if isinstance(value, tuple):
        return tuple(scrub(item) for item in value)
    return mask_text(str(value))


def redact_sensitive(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """structlog processor. Runs after ``format_exc_info`` so tracebacks are scanned too."""
    return cast(dict[str, Any], scrub(event_dict))
