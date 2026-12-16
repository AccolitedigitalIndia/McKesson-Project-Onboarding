"""One record per HTTP attempt, handed to a sink (ADR-0010 D8).

The transport builds an ``ExchangeRecord`` for every attempt, retries included, and gives it to the
sink it was constructed with. The archive is to be written to Azure Blob (ADR-0010 D8); no sink
does that yet, so with no sink the records are built and dropped and nothing is stored.
Secrets (credential headers, secret-looking query parameters) are removed here, before any sink
sees the record; request and response bodies are kept, size-capped, because they belong to the case.
Bodies are NOT redacted: a vendor that puts a credential in a body (an OAuth token response) needs
body redaction added here before the Blob sink is turned on.

A sink must never raise; the transport also guards it, so a failed write cannot fail a vendor call.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol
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
    """The URL with the value of every secret-looking query parameter replaced by ``***``."""
    parts = urlsplit(url)
    if not parts.query:
        return url
    pairs = [(k, MASK if is_secret_name(k) else v) for k, v in parse_qsl(parts.query, True)]
    return urlunsplit(parts._replace(query=urlencode(pairs, safe="*")))


def capture_body(content: bytes | None) -> str | None:
    """The body as text, capped at ``MAX_BODY_BYTES``. None when there is no body."""
    if not content:
        return None
    if len(content) > MAX_BODY_BYTES:
        return content[:MAX_BODY_BYTES].decode("utf-8", "replace") + _TRUNCATED
    return content.decode("utf-8", "replace")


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
