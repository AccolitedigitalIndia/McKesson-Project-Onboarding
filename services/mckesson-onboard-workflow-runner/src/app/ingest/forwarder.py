"""The HTTP call to the runner, and how its answer is read.

``POST /events`` with the ``event-source`` key. The answer decides what the processor does:

* **200 or 202** (accepted, or the same ``dedupe_key`` seen before): delivered.
* **400, 413, 422**: the runner refused *the event itself* and will refuse it every time:
  permanent, dead-letter it. Only these three. A status we did not expect is never taken to be
  about the message.
* **409**, or 404 with the code ``onboarding_not_found`` (no published workflow yet, or the
  onboarding is not there yet): may resolve, so retry, bounded, then dead-letter.
* **Everything else** (401 and 403: a wrong key; 404 without that code and 3xx: a wrong URL or a
  proxy; 408, 429, 5xx, a timeout, no connection): the runner, the route or our configuration is
  the problem, not the message. Retry without limit; nothing is dead-lettered for it.

Redirects are never followed (``follow_redirects=False``, set where the client is built): the
service key must not travel to wherever a redirect points.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any

import httpx
from integration_core import IntegrationError, RequestAuth
from mckesson_logging import get_logger

from app.schemas import EventIn

log = get_logger(__name__)

PERMANENT_STATUSES = frozenset({400, 413, 422})
NOT_YET_CODES = frozenset({"onboarding_not_found"})
_CODE = re.compile(r"[a-z0-9_]{1,64}")


class Verdict(Enum):
    DELIVERED = "delivered"
    PERMANENT = "permanent"
    RETRY_CONFLICT = "retry_conflict"  # bounded: may never resolve
    RETRY_UNAVAILABLE = "retry_unavailable"  # unbounded: not the message's fault


@dataclass(frozen=True)
class Outcome:
    verdict: Verdict
    status: int | None = None
    code: str | None = None  # the runner's error code, never its message
    duplicate: bool = False  # the runner answered 200 "duplicate": it already had this event


def request_id(event: EventIn) -> str:
    """A correlation id for the runner's logs, the same on every attempt for the same event. It is
    a hash: the dedupe key (which carries the Salesforce id) is not sent as it is."""
    return "ingest-" + hashlib.sha256(event.dedupe_key.encode()).hexdigest()[:32]


class Forwarder:
    def __init__(self, client: httpx.AsyncClient, auth: RequestAuth) -> None:
        """``auth``: the OAuth 2.0 client-credentials token for the runner (``Authorization:
        Bearer``). A 401 drops the token, asks for a new one and repeats the call once."""
        self._client = client
        self._auth = auth

    async def _post(self, event: EventIn, rid: str) -> httpx.Response:
        body = event.model_dump(mode="json", exclude_none=True)
        for attempt in (1, 2):
            headers = {**await self._auth.headers(), "x-request-id": rid}
            response = await self._client.post("/events", json=body, headers=headers)
            if response.status_code != 401 or attempt == 2:
                return response
            await self._auth.invalidate()
        raise AssertionError("unreachable")  # pragma: no cover

    async def forward(self, event: EventIn, **context: Any) -> Outcome:
        """``context``: fields added to the log lines (the opportunity id, Kafka coordinates)."""
        began = time.monotonic()
        rid = request_id(event)
        try:
            response = await self._post(event, rid)
        except IntegrationError as exc:
            # no token (the token endpoint is down, or refused the client): not the message's
            # fault, so it is retried and nothing is committed. Never the endpoint's own text.
            log.error(
                "ingest_token_unavailable",
                event_type=event.event_type,
                request_id=rid,
                error_type=type(exc).__name__,
                code=getattr(exc, "code", None),
                duration_ms=_ms(began),
                **context,
            )
            return Outcome(Verdict.RETRY_UNAVAILABLE)
        except httpx.HTTPError as exc:
            log.warning(
                "ingest_forward_failed",
                event_type=event.event_type,
                request_id=rid,
                error_type=type(exc).__name__,
                duration_ms=_ms(began),
                **context,
            )
            return Outcome(Verdict.RETRY_UNAVAILABLE)
        code = _error_code(response)
        outcome = _read(response.status_code, code)
        ignored = _ignored_reason(response)
        if ignored is not None:
            log.info(
                "event_ignored_by_runner",
                event_type=event.event_type,
                request_id=rid,
                reason=ignored,
                **context,
            )
        if outcome.verdict is Verdict.DELIVERED and _is_duplicate(response):
            outcome = replace(outcome, duplicate=True)
            # a corrected update for an opportunity that was already taken in lands here and is
            # not applied (the dedupe key is the opportunity): make it visible
            log.warning(
                "ingest_event_duplicate",
                event_type=event.event_type,
                request_id=rid,
                **context,
            )
        log.info(
            "ingest_event_forwarded",
            event_type=event.event_type,
            request_id=rid,
            status=response.status_code,
            code=code,
            verdict=outcome.verdict.value,
            duration_ms=_ms(began),
            **context,
        )
        return outcome


def _read(status: int, code: str | None) -> Outcome:
    if status in (200, 202):
        return Outcome(Verdict.DELIVERED, status)
    if status == 409 or (status == 404 and code in NOT_YET_CODES):
        return Outcome(Verdict.RETRY_CONFLICT, status, code)
    if status in PERMANENT_STATUSES:
        return Outcome(Verdict.PERMANENT, status, code)
    return Outcome(Verdict.RETRY_UNAVAILABLE, status, code)


def _is_duplicate(response: httpx.Response) -> bool:
    try:
        return bool(response.json().get("status") == "duplicate")
    except (ValueError, AttributeError):
        return False


def _error_code(response: httpx.Response) -> str | None:
    try:
        body = response.json()
        code = body["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None
    # the code ends up in a log line and a dead-letter header: only a short token is trusted, so a
    # proxy's error page cannot put arbitrary text there
    return code if isinstance(code, str) and _CODE.fullmatch(code) else None


def _ignored_reason(response: httpx.Response) -> str | None:
    """The reason when the runner answered 202 ``ignored`` (an existing customer), else None. Only a
    short token is trusted, as for the error code."""
    try:
        body = response.json()
        if body["status"] != "ignored":
            return None
        reason = body["reason"]
    except (ValueError, KeyError, TypeError):
        return None
    return reason if isinstance(reason, str) and _CODE.fullmatch(reason) else None


def _ms(began: float) -> float:
    return round((time.monotonic() - began) * 1000, 2)
