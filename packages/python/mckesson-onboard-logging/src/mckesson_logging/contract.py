"""The log contract (ADR-0005, MPL-1183): one envelope, one open ``attributes`` field.

Every log line is a flat JSON object with a **fixed envelope** (the fields in ``ENVELOPE_FIELDS``)
and at most one extra object, ``attributes``, for anything else. A caller never has to change this
package to log a new field: ``log.info("x", queue="a", attempts=3)`` is written as
``{"event": "x", ..., "attributes": {"queue": "a", "attempts": 3}}``, so the top level stays
the same for the SIEM and for dashboards however many fields services add.

Vocabulary (closed lists, so a typo is caught and not indexed):

- ``category``: where the line comes from (``Category``).
- ``outcome``: how the operation ended (``Outcome``).
- ``actor_type``: who acted (``ActorType``).
- ``level``: ``debug``, ``info``, ``warning`` or ``error``. **warning**: something failed or is
  degraded but processing can carry on (a call failed and will be retried, a fallback was used).
  **error**: an operation failed and cannot go further. If the answer to "can processing carry on?"
  is yes, it is a warning.

``attributes`` rules: a JSON object, nested values allowed; keep the type of a key stable (a key
that is a number in one line is a number in every line); namespace domain data
(``workflow.step``); never put bodies, tokens or personal data in it. It is masked like every
other field, and capped in depth and size. A key used by several services, or needed for an
alert, is promoted into the envelope and ``LOG_SCHEMA_VERSION`` goes up.
"""

from __future__ import annotations

import json
from enum import Enum, StrEnum
from itertools import islice
from typing import Any

LOG_SCHEMA_VERSION = 1

# Bounds on ``attributes``: a line must stay small enough for any log pipeline.
MAX_ATTRIBUTES_BYTES = 8_192
MAX_ATTRIBUTES_DEPTH = 4
_DEPTH_MARKER = "[TRUNCATED: too deep]"
_INVALID_VALUE_CHARS = 64  # a value outside a closed list is kept for debugging, not in full


class Category(StrEnum):
    REQUEST = "request"  # HTTP request lifecycle
    SECURITY = "security"  # sign-in, sessions, access decisions
    BUSINESS = "business"  # business events and state transitions
    DOMAIN_EVENT = "domain_event"  # an event on config.event_definition: received, sent, rejected
    INTEGRATION = "integration"  # calls to and from outside systems
    DATA = "data"  # database access and migrations
    JOB = "job"  # background and scheduled work
    SYSTEM = "system"  # start-up, shutdown, health, configuration
    ERROR = "error"  # unhandled exceptions only


class Outcome(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"  # the operation failed and cannot go further (level error)
    DENIED = "denied"  # refused by an access decision
    REJECTED = "rejected"  # refused because the input is not valid or not on a list
    RETRY = "retry"  # failed, and will be tried again (level warning)
    SKIPPED = "skipped"  # nothing to do, or deliberately not done


class ActorType(StrEnum):
    USER = "user"
    SERVICE = "service"
    SYSTEM = "system"


_ENUM_FIELDS: dict[str, type[StrEnum]] = {
    "category": Category,
    "outcome": Outcome,
    "actor_type": ActorType,
}

# The reserved top-level fields. Anything else a caller passes goes into ``attributes``.
ENVELOPE_FIELDS = frozenset(
    {
        # identity
        "timestamp",
        "level",
        "service",
        "env",
        "version",
        "logger",
        # what happened
        "event",
        "category",
        "outcome",
        # correlation
        "trace_id",
        "span_id",
        "request_id",
        "onboarding_id",  # the case reference
        "tenant_id",  # the tenant the work is for
        # actor
        "idp_user_id",
        "user_id",
        "actor_type",
        # measurement and the outside system
        "duration_ms",
        "retry_count",
        "target_system",
        # errors
        "error_code",
        "error_type",
        "exception",
        "stack",
        # call site (added by structlog)
        "filename",
        "lineno",
        "func_name",
        # contract
        "log_schema_version",
        "attributes",
    }
)

# A legacy name for an envelope field is written under the standard name, so one thing has one name
# in every service (the runner logs its column names; a customer is a tenant, ADR-0008).
_ALIASES = {
    "onboarding_case_uid": "onboarding_id",
    "tenant_uid": "tenant_id",
    "customer_id": "tenant_id",  # a customer is a tenant (ADR-0008)
}

# Request fields stay out of the envelope (a job line has no HTTP request) and go under ``http``.
_NAMESPACED = {"method": "http", "path": "http", "status_code": "http"}


class _TooBig(Exception):
    """The attributes already passed the size cap: stop walking them."""


class _Budget:
    """Counts the size of what ``_limit`` has copied, so a huge value is never walked in full."""

    def __init__(self, limit: int) -> None:
        self.left = limit

    def spend(self, amount: int) -> None:
        self.left -= amount
        if self.left < 0:
            raise _TooBig


def _limit(value: Any, depth: int, budget: _Budget) -> Any:
    """A copy of ``value`` capped in depth, with keys coerced to ``str`` (JSON has no other).

    The cost is bounded: every key and scalar is charged to ``budget`` before it is copied, and
    ``_TooBig`` stops the walk as soon as the cap is passed. A string is measured, never cut: a
    cut secret could escape the masking patterns.
    """
    if isinstance(value, dict):
        if depth >= MAX_ATTRIBUTES_DEPTH:
            return _DEPTH_MARKER
        out: dict[str, Any] = {}
        for k, v in value.items():
            key = k if isinstance(k, str) else str(k)
            budget.spend(len(key) + 4)
            out[key] = _limit(v, depth + 1, budget)
        return out
    if isinstance(value, list | tuple):
        if depth >= MAX_ATTRIBUTES_DEPTH:
            return _DEPTH_MARKER
        items: list[Any] = []
        for v in value:
            budget.spend(2)
            items.append(_limit(v, depth + 1, budget))
        return items
    if isinstance(value, str | bytes | bytearray):
        budget.spend(len(value) + 2)
    else:
        budget.spend(8)  # a number, a bool, None; any other object is measured by the final dump
    return value


def limit_attributes(attributes: dict[str, Any]) -> dict[str, Any]:
    """Cap depth and size. Too big: keep only the key names and say so (the values may be large).

    The walk stops once the cap is passed, so ``original_bytes`` of the summary is then a lower
    bound (what was measured when it stopped), always above ``MAX_ATTRIBUTES_BYTES``.
    """
    budget = _Budget(MAX_ATTRIBUTES_BYTES)
    try:
        limited = _limit(attributes, 0, budget)
        # The walk counts raw lengths; the dump is the real size (escapes, ``default=str`` objects)
        size = len(json.dumps(limited, default=str))
    except _TooBig:
        size = MAX_ATTRIBUTES_BYTES + 1 - budget.left  # the measured part, a lower bound
    except (TypeError, ValueError):  # for example a circular reference
        size = MAX_ATTRIBUTES_BYTES + 1
    else:
        if size <= MAX_ATTRIBUTES_BYTES:
            return limited  # type: ignore[no-any-return]
    keys = sorted(str(k) for k in islice(attributes, 50))
    return {"truncated": True, "original_bytes": size, "keys": keys}


def _enum_value(field: str, value: Any) -> str | None:
    """The canonical value of an enum field, or None when it is not in the closed list."""
    raw = value.value if isinstance(value, Enum) else value
    try:
        return str(_ENUM_FIELDS[field](raw).value)
    except ValueError:
        return None


def shape_contract(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """structlog processor: fix the envelope, move everything else into ``attributes``.

    Runs before masking, so ``attributes`` is masked like the rest. Keys starting with ``_`` belong
    to the logging machinery (``ProcessorFormatter`` adds ``_record``) and are left alone.
    """
    given = event_dict.pop("attributes", None)
    attributes: dict[str, Any] = {}
    if isinstance(given, dict):
        attributes.update(given)
    elif given is not None:
        attributes["value"] = given

    shaped: dict[str, Any] = {}
    aliased: dict[str, Any] = {}
    request_fields: dict[str, Any] = {}
    for key, value in event_dict.items():
        if key in _ALIASES:
            if value is not None:
                aliased[key] = value
        elif key.startswith("_"):
            shaped[key] = value
        elif key in _ENUM_FIELDS:
            canonical = _enum_value(key, value)
            if canonical is None:
                attributes.setdefault(f"{key}_invalid", str(value)[:_INVALID_VALUE_CHARS])
            else:
                shaped[key] = canonical
        elif key in ENVELOPE_FIELDS:
            shaped[key] = value
        elif key in _NAMESPACED:
            request_fields[key] = value
        else:
            attributes.setdefault(key, value)  # a key the caller put in attributes itself wins

    # A canonical field the caller gave (or a context bound) wins. Otherwise the first alias in the
    # ``_ALIASES`` order is used. An alias value that is not used stays under its own name in
    # ``attributes``, so no value is lost.
    for alias, canonical_name in _ALIASES.items():
        if alias not in aliased:
            continue
        if shaped.get(canonical_name) is None:
            shaped[canonical_name] = aliased[alias]
        else:
            attributes.setdefault(alias, aliased[alias])

    if request_fields:
        existing = attributes.get("http")
        if existing is None:
            attributes["http"] = request_fields
        elif isinstance(existing, dict):
            # A new dict: the caller's own ``http`` object is never changed. Its keys win.
            attributes["http"] = {**request_fields, **existing}
        else:
            # The caller used ``http`` for something else: keep both, the request fields flat under
            # ``http_request`` so none of them is dropped.
            attributes["http_request"] = request_fields

    shaped["log_schema_version"] = LOG_SCHEMA_VERSION
    if attributes:
        shaped["attributes"] = limit_attributes(attributes)
    return shaped
