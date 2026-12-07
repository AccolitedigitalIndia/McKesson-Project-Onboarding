"""Secret masking shared by everything that records an Okta exchange.

Used by the cold-storage archive (`exchange_archive`) and by the invitation-service demo print.
A header name or JSON key is a secret when it contains one of `_SECRET_PARTS` (case-insensitive,
ignoring `-` and `_`). Its value is replaced with `***`; everything else is kept as is.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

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
    return {k: _mask_header(k, v) for k, v in headers.items()}


def _mask_header(name: str, value: str) -> str:
    if is_secret(name):
        return MASK
    lowered = name.lower()
    if lowered == "location":
        return mask_url(value)
    if lowered == "link":  # pagination: `<url>; rel="next"`, and the URL can carry a search term
        return _LINK_URL.sub(lambda m: f"<{mask_url(m.group(1))}>", value)
    return value


def mask_json(value: Any) -> Any:
    """A copy of `value` with every secret-looking field replaced by `***`."""
    if isinstance(value, dict):
        return {k: (MASK if is_secret(str(k)) else mask_json(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_json(v) for v in value]
    return value


_USERS_SEGMENT = re.compile(r"^(.*?/users)/([^/]+)(/.*)?$")
_OKTA_ID = re.compile(r"^(00[A-Za-z0-9]{10,}|me)$")  # Okta ids are 20 characters, `00u...`
_LINK_URL = re.compile(r"<([^>]*)>")
# The only query parameters kept: they hold a flag or a paging position, never a person.
_SAFE_QUERY_NAMES = frozenset({"activate", "sendemail", "limit", "after"})
UNPARSEABLE_URL = "(unparseable url)"


def _mask_query(query: str) -> str:
    """The query with every value masked except those of the known-safe parameters."""
    parts = []
    for part in query.split("&"):
        name, sep, _value = part.partition("=")
        if sep and unquote(name).lower() in _SAFE_QUERY_NAMES and not is_secret(unquote(name)):
            parts.append(part)
        else:
            parts.append(f"{name}={MASK}" if sep else MASK)  # a bare token is masked whole
    return "&".join(parts)


def mask_url(url: str) -> str:
    """A copy of `url` that holds no personal data or secret.

    The segment after `/users/` is kept only when it is an Okta id (or `me`); a login, whether an
    email or a short username, raw or percent-encoded, becomes `{login}`. In the query only the
    values of `activate`, `sendEmail`, `limit` and `after` are kept; every other value (a search
    term, a filter, a token) is `***`. Input that cannot be parsed is replaced by a fixed note.
    This never raises.
    """
    try:
        parts = urlsplit(url)
        path = parts.path
        match = _USERS_SEGMENT.match(path)
        if match is not None and not _OKTA_ID.match(match.group(2)):
            path = f"{match.group(1)}/{{login}}{match.group(3) or ''}"
        query = _mask_query(parts.query) if parts.query else parts.query
        return urlunsplit((parts.scheme, parts.netloc, path, query, parts.fragment))
    except ValueError:
        return UNPARSEABLE_URL
