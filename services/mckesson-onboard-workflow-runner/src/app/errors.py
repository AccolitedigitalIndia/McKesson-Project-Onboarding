"""One error body for every handled failure: the standard envelope of ADR-0005.

``{"error": {"code", "message", "reference"}}``. The reference is the request id, which is also
the ``x-request-id`` header and the correlation id on every log line. Unhandled errors are not
caught here: the correlation middleware logs ``unhandled_exception`` and returns the same envelope
with ``internal_error``. Messages are fixed per code and never echo the payload.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def _rule(error: dict[str, Any]) -> str | None:
    """Which rule a field broke, for the message: the rule, never the submitted value."""
    kind = error.get("type")
    ctx = error.get("ctx") or {}
    if kind == "string_pattern_mismatch":
        return f"must match {ctx.get('pattern')}"
    if kind == "string_too_short":
        return f"at least {ctx.get('min_length')} characters"
    if kind == "string_too_long":
        return f"at most {ctx.get('max_length')} characters"
    if kind == "missing":
        return "is required"
    if kind == "extra_forbidden":
        return "is not allowed"
    if kind == "value_error":  # our own validators: they name keys and rules, not values
        return str(error.get("msg", "")).removeprefix("Value error, ") or None
    return None


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


# The 503 codes of the services the runner depends on (``identity.IdentityUnavailable``,
# ``config_client.ConfigUnavailable``, and ``service_unavailable`` of the case-service and the
# user-service, ``clients.errors.ServiceUnavailable``). A failure with one of them says nothing
# about the event or the action: the dependency was down. It is retried, and is never counted as
# an attempt.
OUTAGE_CODES = frozenset({"identity_unavailable", "config_unavailable", "service_unavailable"})


# The statuses of a service that is down, overloaded or slow (a request timeout, too many requests).
# A 401/403 (the runner's key is refused), a status this client does not know and any other 5xx
# (often one poison request) are NOT an outage: they count as ordinary attempts, so they end in
# ``failed`` / ``dead_letter`` for a person to see. ``is_outage`` also asks for one of the two
# Unavailable errors of ``OUTAGE_CODES``: only those carry this classification.
TRANSIENT_STATUSES = frozenset({408, 425, 429, 502, 503, 504})

# After this long an event or an action that still fails "by outage" is counted as an ordinary
# attempt, so a service that is down for good (or a fault that only looks like an outage) reaches
# ``failed`` / ``dead_letter`` instead of retrying for ever.
OUTAGE_GIVE_UP_SECONDS = 3600


# How long a row or an event waits after an outage: 30 s, doubling for each deferral in a row, at
# most 10 minutes. The count and the time of the FIRST outage of the run are kept in ``last_error``
# ("IdentityUnavailable (outage 3 since 2026-12-20T10:00:00Z)"), so no column is needed. Any other
# failure overwrites ``last_error`` with the plain error type: the note is gone, and the next outage
# starts again at 1 (so the give-up time runs from that outage, not from before it).
OUTAGE_RETRY_SECONDS = 30
MAX_OUTAGE_RETRY_SECONDS = 600
_OUTAGE_NOTE = re.compile(
    r" \(outage (\d{1,6})(?: since (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})Z)?\)$"
)


@dataclass(frozen=True)
class OutageNote:
    count: int  # deferrals in a row
    since: datetime | None  # when the first of them happened (UTC); None for an older note


def parse_outage_note(last_error: str | None) -> OutageNote | None:
    """The outage note at the end of a ``last_error``, or None. Anchored: a value that only looks
    like one in the middle of the text is not read."""
    found = _OUTAGE_NOTE.search(last_error or "")
    if found is None:
        return None
    since = datetime.fromisoformat(found.group(2)).replace(tzinfo=UTC) if found.group(2) else None
    return OutageNote(int(found.group(1)), since)


def next_outage_note(
    error_type: str, last_error: str | None, now: datetime | None = None
) -> tuple[str, int, float]:
    """The note for one more deferral: (the new ``last_error``, the count, seconds since the FIRST
    outage of the run BEFORE this one). A row that waited legitimately has no note yet, so its
    first outage is at age 0 whatever the age of the row."""
    now = now or datetime.now(UTC)
    previous = parse_outage_note(last_error)
    count = (previous.count if previous else 0) + 1
    since = previous.since if previous and previous.since else now
    age = max((now - since).total_seconds(), 0.0)
    stamp = since.strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{error_type} (outage {count} since {stamp})", count, age


def outage_delay(count: int) -> int:
    """The wait before the ``count``-th retry after an outage."""
    return int(
        min(OUTAGE_RETRY_SECONDS * 2 ** max(min(count, 20) - 1, 0), MAX_OUTAGE_RETRY_SECONDS)
    )


def is_outage(exc: BaseException) -> bool:
    """True if ``exc`` is a transient outage of the user-service or the configurator-service
    (unreachable, timeout, 502/503/504). The caller still applies ``OUTAGE_GIVE_UP_SECONDS``."""
    return (
        isinstance(exc, ApiError)
        and exc.status_code == 503
        and exc.code in OUTAGE_CODES
        and getattr(exc, "transient", True)
    )


def envelope(request: Request, code: str, message: str) -> dict[str, dict[str, str]]:
    reference = str(getattr(request.state, "request_id", ""))
    return {"error": {"code": code, "message": message, "reference": reference}}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(envelope(request, exc.code, exc.message), status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # The field and the rule it broke; the submitted values are never echoed back.
        rules: dict[str, list[str]] = {}
        for e in exc.errors():
            field = ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0])
            rule = _rule(e)
            rules.setdefault(field, [])
            if rule and rule not in rules[field]:
                rules[field].append(rule)
        described = [
            f"{field} ({'; '.join(found)})" if found else field
            for field, found in sorted(rules.items())
        ]
        return JSONResponse(
            envelope(request, "validation_error", f"Invalid request: {', '.join(described)}"),
            status_code=422,
        )
