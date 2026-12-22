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
import math
from enum import Enum, StrEnum
from itertools import islice
from typing import Any

LOG_SCHEMA_VERSION = 1

# Bounds on ``attributes``: a line must stay small enough for any log pipeline.
MAX_ATTRIBUTES_BYTES = 8_192
MAX_ATTRIBUTES_DEPTH = 4
_DEPTH_MARKER = "[TRUNCATED: too deep]"
_OBJECT_COST = 64  # a flat cost for an object of any other type (its str() is cut, below)
_OBJECT_CHARS = 256
_MAX_INT_BITS = 12_000  # about 3,600 digits; json.dumps refuses more than 4,300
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
    # the operation failed and cannot go further (normally level error; a cancelled call is a
    # warning)
    FAILURE = "failure"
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
        "client_ip",  # where the request came from (see ``client_ip`` in middleware.py)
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
# in every service (the runner logs its column names). ``customer_id`` is not one of them: the
# BFF's value is a customer slug the client supplies, not a tenant uid, so it stays a plain field
# (``attributes.customer_id``) until the BFF can bind the resolved tenant uid as ``tenant_id``.
_ALIASES = {
    "onboarding_case_uid": "onboarding_id",
    "tenant_uid": "tenant_id",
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


def _safe_str(value: Any) -> str:
    """``str(value)`` that never raises: logging must not break the code that calls it."""
    try:
        text = str(value)
        # a ``__str__`` may return a ``str`` subclass whose methods raise: return an exact ``str``
        return text if type(text) is str else str.__str__(text)
    except Exception:
        return f"<{type(value).__name__}>"


_SCALARS = (str, int, float, bool, type(None))


def _envelope_value(value: Any) -> Any:
    """An envelope field holds a plain scalar: anything else is written as its safe ``str``.

    The masking step after this processor calls ``str()`` on an object it does not know, so a raw
    object with a raising ``__str__`` would break the logging call there.
    """
    return value if type(value) in _SCALARS else _safe_str(value)


def _limit(value: Any, depth: int, budget: _Budget) -> Any:
    """A copy of ``value`` capped in depth, with keys coerced to ``str`` (JSON has no other).

    The cost is bounded: every key and scalar is charged to ``budget`` before it is copied, and
    ``_TooBig`` stops the walk as soon as the cap is passed. A ``str`` is measured, never cut: a
    cut secret could escape the masking patterns. Any other object is not a string the caller
    built: it costs a flat amount and is written as its ``str()`` cut at ``_OBJECT_CHARS``.
    """
    if isinstance(value, dict):
        if depth >= MAX_ATTRIBUTES_DEPTH:
            return _DEPTH_MARKER
        out: dict[str, Any] = {}
        for k, v in value.items():
            key = k if isinstance(k, str) else _safe_str(k)
            budget.spend(len(key) + 4)
            if key in out:  # 1 and "1" are one key after coercion: keep both, "1" then "1_2"
                n = 2
                while f"{key}_{n}" in out:
                    n += 1
                key = f"{key}_{n}"
            out[key] = _limit(v, depth + 1, budget)
        return out
    if isinstance(value, list | tuple | set | frozenset):
        if depth >= MAX_ATTRIBUTES_DEPTH:
            return _DEPTH_MARKER
        items: list[Any] = []
        elements: Any = value
        if isinstance(value, set | frozenset):  # a stable order, so a line is the same each time
            try:
                elements = sorted(value, key=_safe_str)
            except Exception:  # an element whose hash or str misbehaves: iteration order
                elements = value
        for v in elements:
            budget.spend(2)
            items.append(_limit(v, depth + 1, budget))
        return items
    if isinstance(value, str | bytes | bytearray):
        budget.spend(len(value) + 2)
        return value
    if value is None or isinstance(value, bool):
        budget.spend(8)
        return value
    if isinstance(value, int):
        if value.bit_length() > _MAX_INT_BITS:  # the JSON dump refuses a very long int
            digits = int(value.bit_length() * 0.30103) + 1
            budget.spend(digits)
            return f"<int of {digits} digits>"
        budget.spend(value.bit_length() // 3 + 2)  # at least the number of digits
        return value
    if isinstance(value, float):
        budget.spend(8)
        if math.isfinite(value):
            return value
        return "NaN" if math.isnan(value) else ("inf" if value > 0 else "-inf")
    budget.spend(_OBJECT_COST)
    return _safe_str(value)[:_OBJECT_CHARS]


def _copy_mapping(given: Any) -> dict[str, Any] | None:
    """A plain-dict copy of a caller's mapping, or None when copying it raises.

    A dict subclass can raise from ``keys()``, ``items()`` or ``__iter__``: logging must not.
    """
    try:
        return dict(given.items())
    except Exception:
        return None


def _unreadable(given: Any) -> dict[str, Any]:
    """What is written in place of a mapping that cannot be copied: its cut ``str()``."""
    return {"value": _safe_str(given)[:_OBJECT_CHARS]}


def limit_attributes(attributes: dict[str, Any]) -> dict[str, Any]:
    """Cap depth and size. Too big: keep only the key names and say so (the values may be large).

    The walk stops once the cap is passed, so ``original_bytes`` of the summary is then a lower
    bound (what was measured when it stopped), always above ``MAX_ATTRIBUTES_BYTES``. Whatever
    goes wrong while measuring (an object that cannot be rendered) gives the summary too, with
    ``error`` set to the exception type name (never its message): this function never raises.
    """
    budget = _Budget(MAX_ATTRIBUTES_BYTES)
    error: str | None = None
    try:
        limited = _limit(attributes, 0, budget)
        # The walk counts raw lengths; the dump is the real size (escapes, non-ASCII, quotes)
        size = len(json.dumps(limited, default=str, allow_nan=False))
    except _TooBig:
        size = MAX_ATTRIBUTES_BYTES + 1 - budget.left  # the measured part, a lower bound
    except Exception as exc:  # an unrenderable object, a circular reference, ...
        size = max(MAX_ATTRIBUTES_BYTES - budget.left, 1)  # a lower bound, like above
        error = type(exc).__name__
    else:
        if size <= MAX_ATTRIBUTES_BYTES:
            return limited  # type: ignore[no-any-return]
    keys = ["<unrenderable>"]
    try:
        keys = sorted(_safe_str(k) for k in islice(attributes, 50))
    except Exception:
        pass
    summary: dict[str, Any] = {"truncated": True, "original_bytes": size, "keys": keys}
    if error is not None:
        summary["error"] = error
    return summary


def _enum_value(field: str, value: Any) -> str | None:
    """The canonical value of an enum field, or None when it is not in the closed list."""
    try:
        raw = value.value if isinstance(value, Enum) else value
        return str(_ENUM_FIELDS[field](raw).value)
    except Exception:  # not on the list (ValueError), or a value whose repr raises
        return None


def resolve_explicit_aliases(
    _logger: Any, _method: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """structlog processor, first in the chain: an alias the call passed counts as the field.

    It runs before the context is merged, so it sees only what the call itself passed. An explicit
    ``tenant_uid=`` / ``onboarding_case_uid=`` is renamed to its standard name
    (so it beats a value bound by ``log_context``, like an explicit ``tenant_id=`` does: it
    replaces the bound canonical value, and that context value is not kept anywhere) unless the
    call also passed the standard name: then ``shape_contract`` keeps the standard name and moves
    the alias under ``attributes``. Aliases that come from the context are left to
    ``shape_contract``.
    """
    for alias, canonical_name in _ALIASES.items():
        value = event_dict.get(alias)
        if value is not None and event_dict.get(canonical_name) is None:
            event_dict[canonical_name] = value
            del event_dict[alias]
    return event_dict


# Identity and call-site fields the logging machinery owns: a caller's kwarg of this name is data
# about something else (the downstream service, an upload's file name), never the envelope. It is
# kept under ``attributes`` with the same name. ``version`` is left out on purpose: a service's
# start-up line sets the envelope version with ``version=``.
_RESERVED_IDENTITY = ("service", "env", "filename", "lineno", "func_name")


def reserve_identity_fields(
    _logger: Any, _method: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """structlog processor, first in the chain: keep an identity-named kwarg out of the envelope.

    ``service``, ``env``, ``filename``, ``lineno`` and ``func_name`` passed by the call are moved
    into ``attributes`` under the same name (merged into the call's own ``attributes`` object, in
    which an entry already there wins). It sees only what the call passed, as it runs before the
    context is merged and before the static and call-site fields are added. It never raises.
    """
    moved = {key: event_dict.pop(key) for key in _RESERVED_IDENTITY if key in event_dict}
    if not moved:
        return event_dict
    given = event_dict.get("attributes")
    merged: dict[str, Any] = dict(moved)
    if isinstance(given, dict):
        copied = _copy_mapping(given)
        merged.update(copied if copied is not None else _unreadable(given))
    elif given is not None:
        merged["value"] = given
    event_dict["attributes"] = merged
    return event_dict


def shape_contract(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """structlog processor: fix the envelope, move everything else into ``attributes``.

    Runs before masking, so ``attributes`` is masked like the rest. Keys starting with ``_`` belong
    to the logging machinery (``ProcessorFormatter`` adds ``_record``) and are left alone.
    """
    given = event_dict.pop("attributes", None)
    attributes: dict[str, Any] = {}
    if isinstance(given, dict):
        copied = _copy_mapping(given)
        attributes.update(copied if copied is not None else _unreadable(given))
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
            if value is None:
                continue
            canonical = _enum_value(key, value)
            if canonical is None:
                attributes.setdefault(f"{key}_invalid", _safe_str(value)[:_INVALID_VALUE_CHARS])
            else:
                shaped[key] = canonical
        elif key in ENVELOPE_FIELDS:
            shaped[key] = _envelope_value(value)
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
            shaped[canonical_name] = _envelope_value(aliased[alias])
        elif _safe_str(aliased[alias]) != _safe_str(shaped[canonical_name]):
            attributes.setdefault(alias, aliased[alias])
        # the same value under both names (a bound ``onboarding_id`` and an explicit
        # ``onboarding_case_uid``) is written once

    if request_fields:
        existing = attributes.get("http")
        if existing is None:
            attributes["http"] = request_fields
        elif isinstance(existing, dict):
            # A new dict: the caller's own ``http`` object is never changed. Its keys win.
            copied_http = _copy_mapping(existing)
            if copied_http is None:  # unreadable: keep the request fields flat, as below
                attributes["http"] = _unreadable(existing)
                attributes["http_request"] = request_fields
            else:
                attributes["http"] = {**request_fields, **copied_http}
        else:
            # The caller used ``http`` for something else: keep both, the request fields flat under
            # ``http_request`` so none of them is dropped.
            attributes["http_request"] = request_fields

    shaped["log_schema_version"] = LOG_SCHEMA_VERSION
    if attributes:
        shaped["attributes"] = limit_attributes(attributes)
    return shaped
