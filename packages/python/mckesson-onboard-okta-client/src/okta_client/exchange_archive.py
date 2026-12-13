"""A full record of each Okta call (request and response) for an audit archive.

`OktaResponseLog` keeps metadata only. This module builds the complete exchange, with secrets
masked (see `redaction`), and hands it to an `ExchangeSink`. The invitation-service's sink writes
it to Azure Blob (cold) storage; this package knows nothing about Azure.

What is stored: method, URL, headers, JSON bodies, status, duration and the request id of the
caller (read from the structlog context that `mckesson_logging` binds). What is never stored: the
Authorization header (the Okta admin token), cookies, and any field holding a token, a password or
an activation link. Those are `***`. The URL is masked too (`redaction.mask_url`): the login of a
user lookup is `{login}` and query values other than flags and paging are `***`. The record still
contains the invitee's email and name, because they are in Okta's request and response bodies.

A sink must never raise into the caller; `record_exchange` also swallows anything it throws.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
import structlog

from okta_client.redaction import mask_headers, mask_json, mask_url

log = structlog.get_logger(__name__)

SCHEMA_VERSION = 1
_MAX_BODY_BYTES = 64 * 1024
# Set on a request (`request.extensions`) once `exchange_capture` has recorded it, so an explicit
# sink on the client does not store the same call a second time.
CAPTURED_KEY = "onboard_exchange_captured"


class ExchangeSink(Protocol):
    """Receives one record per Okta call. Must be quick and must not block the event loop."""

    def submit(self, record: dict[str, Any]) -> None: ...


def _content(message: httpx.Request | httpx.Response) -> bytes | None:
    """The body bytes, or None when it is a stream that has not been read (and must stay unread)."""
    try:
        return message.content
    except (httpx.RequestNotRead, httpx.ResponseNotRead):
        return None


def _body(content: bytes | None) -> Any:
    if content is None:
        return "(streamed body not stored)"
    if not content:
        return None
    if len(content) > _MAX_BODY_BYTES:
        return f"(body of {len(content)} bytes not stored: over {_MAX_BODY_BYTES} bytes)"
    try:
        return mask_json(json.loads(content))
    except ValueError:
        return f"(non-JSON body of {len(content)} bytes not stored)"


def build_record(
    request: httpx.Request,
    response: httpx.Response | None,
    *,
    duration_ms: float,
    failure: str | None = None,
) -> dict[str, Any]:
    """The archive record for one call. `response` is None when Okta could not be reached."""
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    record: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "time": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "request_id": request_id,
        "service": os.getenv("SERVICE_NAME"),  # which service made the call (one shared container)
        "duration_ms": round(duration_ms, 1),
        "request": {
            "method": request.method,
            "url": mask_url(str(request.url)),
            "headers": mask_headers(request.headers),
            "body": _body(_content(request)),
        },
        "response": None,
    }
    if response is not None:
        record["response"] = {
            "status_code": response.status_code,
            "headers": mask_headers(response.headers),
            "body": _body(_content(response)),
        }
    if failure:
        record["failure"] = failure  # e.g. a network error class name
    return record


def record_exchange(
    sink: ExchangeSink | None,
    request: httpx.Request,
    response: httpx.Response | None,
    *,
    duration_ms: float,
    failure: str | None = None,
    force: bool = False,
) -> None:
    """Build and submit one record. Archiving must never break an Okta call.

    A request that `exchange_capture` has already recorded is skipped, so a client that also has an
    explicit sink does not store the call twice. `force` is for the capture hook's own submit.
    """
    if sink is None or (not force and request.extensions.get(CAPTURED_KEY)):
        return
    try:
        sink.submit(build_record(request, response, duration_ms=duration_ms, failure=failure))
    except Exception as exc:  # noqa: BLE001 - a failing archive must not fail an invitation
        log.warning("okta_exchange_archive_failed", error=type(exc).__name__)
