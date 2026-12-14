"""The archive record: one JSON object per call, request and response, for the audit store.

What is stored: method, URL, masked headers, the response status, masked headers and body, the
attempt count, timing and the ids that tie it to the caller (`response_id`, and the `request_id` of
the logging context). What is masked: the Authorization header, cookies and any header whose name
looks like a secret (`okta_client.redaction`), query values of secret-named parameters, and JSON
body keys holding token, secret, password, passcode, api key, authorization or cookie.
Personal-data masking is **off** on purpose: NPI data is public provider data and an audit copy with
blanked names and addresses is worthless. Retention of those copies is an open decision.

A sink must never raise into the caller; `safe_submit` also swallows anything one throws.
"""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import unquote, urlsplit, urlunsplit

import structlog
from mckesson_logging import get_logger
from okta_client.redaction import MASK, is_secret, mask_headers

from thirdparty_client.services import ThirdPartyService

log = get_logger(__name__)

SCHEMA_VERSION = 1
_UNPARSEABLE_URL = "(unparseable url)"
# A JSON key is a secret when it holds one of these. Narrower than `okta_client.redaction` on
# purpose: that one also masks a key named exactly `code` (an OAuth code), which in vendor data is
# a taxonomy code, and `credential` / `handle` / `answer`, which are ordinary fields there.
_BODY_SECRET_PARTS = (
    "token",
    "secret",
    "password",
    "passcode",
    "apikey",
    "authorization",
    "cookie",
)


class ExchangeSink(Protocol):
    """Receives one record per call. Must be quick and must not block the event loop."""

    def submit(self, record: dict[str, Any]) -> None: ...


def mask_query_url(url: str) -> str:
    """`url` with the value of every secret-named query parameter replaced. Never raises."""
    try:
        parts = urlsplit(url)
        if not parts.query:
            return url
        kept = []
        for part in parts.query.split("&"):
            name, sep, _value = part.partition("=")
            kept.append(f"{name}={MASK}" if sep and is_secret(unquote(name)) else part)
        return urlunsplit(parts._replace(query="&".join(kept)))
    except ValueError:
        return _UNPARSEABLE_URL


def _mask_body(value: Any) -> Any:
    """A copy of a parsed JSON body with the value of every secret-named key replaced."""
    if isinstance(value, dict):
        return {
            key: MASK if _is_secret_key(str(key)) else _mask_body(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_mask_body(item) for item in value]
    return value


def _is_secret_key(name: str) -> bool:
    lowered = name.lower().replace("-", "").replace("_", "")
    return any(part in lowered for part in _BODY_SECRET_PARTS)


def _body(content: bytes | None) -> tuple[Any, str]:
    """The body as it is stored and how it is encoded: `json`, `text`, `base64` or `none`."""
    if not content:
        return None, "none"
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return base64.b64encode(content).decode("ascii"), "base64"
    try:
        return _mask_body(json.loads(text)), "json"
    except ValueError:
        return text, "text"


def build_record(
    *,
    response_id: str,
    service: ThirdPartyService,
    method: str,
    url: str,
    request_headers: Mapping[str, str],
    status_code: int | None,
    response_headers: Mapping[str, str] | None,
    body: bytes | None,
    attempts: int,
    duration_ms: float,
    failure: str | None = None,
    attempt_log: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The archive record of one call. `status_code` is None when no response arrived."""
    moment = (now or datetime.now(UTC)).astimezone(UTC)
    record: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "time": moment.isoformat(timespec="milliseconds"),
        "response_id": response_id,
        "request_id": structlog.contextvars.get_contextvars().get("request_id"),
        "service": os.getenv("SERVICE_NAME"),  # which service made the call (one shared container)
        "third_party_service": service.value,
        "attempts": attempts,
        "duration_ms": round(duration_ms, 1),
        "request": {
            "method": method,
            "url": mask_query_url(url),
            "headers": mask_headers(request_headers),
        },
        "response": None,
    }
    if status_code is not None:
        stored, encoding = _body(body)
        record["response"] = {
            "status_code": status_code,
            "headers": mask_headers(response_headers or {}),
            "body": stored,
            "body_encoding": encoding,
        }
    if failure:
        record["failure"] = failure  # an exception class name, never its message
    if attempt_log:
        # The attempts that were retried (status code or exception class); the last one is the
        # record's own response or failure.
        record["attempt_log"] = [dict(entry) for entry in attempt_log]
    return record


def safe_submit(sink: ExchangeSink | None, record: dict[str, Any]) -> None:
    """Hand `record` to the sink. Archiving must never break a call, so nothing escapes."""
    if sink is None:
        return
    try:
        sink.submit(record)
    except Exception as exc:  # noqa: BLE001 - a failing archive must not fail a call
        # The class only: a message can carry a path, a URL or a payload.
        log.warning("thirdparty_archive_failed", error=type(exc).__name__)
