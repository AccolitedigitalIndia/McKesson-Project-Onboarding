"""One record per HTTP attempt, handed to a sink (ADR-0011 D8).

The transport builds an ``ExchangeRecord`` for every attempt, retries included, and gives it to the
sink it was constructed with. The Blob sink (``integration_storage.BlobExchangeSink``) archives it
to Azure Blob (ADR-0011 D8) when the audit is on and the adapter allows it. What is kept, and for
how long, is ``AuditConfig`` (``config.py``).
Secrets are removed here, before any sink sees the record: credential headers, secret-looking
query parameters and secret-named fields of a JSON or form body. A body that is neither is not
kept. Bodies are size-capped, or left out entirely when the audit says so.

A sink must never raise; the transport also guards it, so a failed write cannot fail a vendor call.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MASK = "***"
MAX_BODY_BYTES = 64 * 1024
_TRUNCATED = "...[truncated]"

# A header or query parameter whose name contains one of these carries a credential.
_SECRET_NAME_PARTS = (
    "authorization",
    "token",
    "secret",
    "password",
    "passwd",
    "api-key",
    "apikey",
    "api_key",
    "x-api",
    "cookie",
    "signature",
    "credential",
    "key",
)


def is_secret_name(name: str) -> bool:
    # Deliberately broad: "key" also masks ``Idempotency-Key`` in the record. Nothing is lost, the
    # record keeps ``idempotency_key`` as its own field.
    lowered = name.lower()
    return any(part in lowered for part in _SECRET_NAME_PARTS)


def strip_secret_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """A copy of the headers with every credential value replaced by ``***``."""
    return {k: (MASK if is_secret_name(k) else v) for k, v in headers.items()}


def strip_url_secrets(url: str) -> str:
    """The URL with the user-info (``user:password@``) and the value of every secret-looking query
    parameter replaced by ``***``."""
    parts = urlsplit(url)
    if "@" in parts.netloc:
        parts = parts._replace(netloc=f"{MASK}@{parts.netloc.rpartition('@')[2]}")
    if parts.query:
        pairs = [(k, MASK if is_secret_name(k) else v) for k, v in parse_qsl(parts.query, True)]
        parts = parts._replace(query=urlencode(pairs, safe="*"))
    return urlunsplit(parts)


_OMITTED = "[body omitted: not JSON or form data]"


def _mask_fields(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: (MASK if isinstance(k, str) and is_secret_name(k) else _mask_fields(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_mask_fields(v) for v in value]
    return value


def redact_body(text: str) -> str:
    """The body with every secret-named field masked. JSON and form-encoded bodies are read; any
    other body cannot be checked, so it is replaced by a marker rather than kept."""
    try:
        parsed = json.loads(text)
    except ValueError:
        pairs = parse_qsl(text, keep_blank_values=True)
        if not pairs or "=" not in text or text.lstrip().startswith(("<", "{", "[")):
            return _OMITTED
        return urlencode([(k, MASK if is_secret_name(k) else v) for k, v in pairs], safe="*")
    if not isinstance(parsed, dict | list):
        return text
    return json.dumps(_mask_fields(parsed), separators=(",", ":"), ensure_ascii=False)


def capture_body(
    content: bytes | None, *, max_bytes: int = MAX_BODY_BYTES, store: bool = True
) -> str | None:
    """The redacted body as text, capped at ``max_bytes``. None when there is no body or the audit
    does not keep bodies."""
    if not content or not store:
        return None
    text = redact_body(content.decode("utf-8", "replace"))
    encoded = text.encode("utf-8")
    if len(encoded) > max_bytes:
        return encoded[:max_bytes].decode("utf-8", "replace") + _TRUNCATED
    return text


@dataclass(frozen=True)
class ExchangeRecord:
    adapter: str
    operation: str
    method: str
    url: str  # secrets already removed
    attempt: int  # 1 for the first request
    request_headers: dict[str, str]  # secrets already removed
    request_body: str | None
    status_code: int | None  # None: no answer (a timeout, a refused connection)
    response_body: str | None
    error: str | None  # the exception class name when there was no answer
    duration_ms: float
    request_id: str | None = None  # our correlation id
    idempotency_key: str | None = None


class ExchangeSink(Protocol):
    async def record(self, record: ExchangeRecord) -> None:
        """Store the record. Must not raise."""
        ...
