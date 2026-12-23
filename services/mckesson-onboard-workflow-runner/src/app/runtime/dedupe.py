"""What makes two events of one type the same event: the duplicate rule of the event type.

An event type may carry a rule (``config.event_definition.dedupe_rule``)::

    {"parts": ["event_type", "subject.ident", "status"], "on_duplicate": "ignore"}

With a rule the runner builds the ``dedupe_key`` itself from the ``parts`` of the envelope, so every
sender (the Kafka ingest, ``POST /events``, MuleSoft) gets the same answer. Without one the key the
sender gave is used.

* ``parts`` are envelope fields, in order: ``event_type``, ``status``, ``subject.system``,
  ``subject.ident``, ``occurred_at`` or ``values.<data field key>``. A ``values.`` part must be a
  data field the catalog knows that is **not** personal data (the caller checks that, see
  ``value_part_keys``), so a personal value never makes a key.
* ``on_duplicate`` is ``ignore`` (the first event is kept, the repeat is answered 200) or
  ``accept_as_correction`` (the repeat is stored as a new event, under the key and ``#2``, ``#3``).
* A part the event does not carry is refused (422 ``dedupe_field_missing``): the runner never
  guesses a key.

The key is a hash of the parts, so a business id never sits in the ``dedupe_key`` column. Nothing
here logs a value: only the part names (ADR-0005). The module reads no database.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from app.errors import ApiError
from app.schemas import EventIn

KEY_VERSION = "dd1"  # the key format: a change to how it is built changes this prefix
FIXED_PARTS = frozenset({"event_type", "status", "subject.system", "subject.ident", "occurred_at"})
VALUES_PREFIX = "values."
ON_DUPLICATE = ("ignore", "accept_as_correction")
MAX_PARTS = 8
_FIELD_KEY = re.compile(r"^[a-z][a-z0-9_]{0,59}$")


class DedupeRuleInvalid(Exception):
    """The stored rule is not one this runner can apply (a configuration fault, not the event's)."""


@dataclass(frozen=True)
class DedupeRule:
    parts: tuple[str, ...]
    on_duplicate: str = "ignore"

    @property
    def corrects(self) -> bool:
        return self.on_duplicate == "accept_as_correction"


def parse_rule(raw: dict[str, Any] | None) -> DedupeRule | None:
    """The rule of an event type, or None when it has none. Raises ``DedupeRuleInvalid``."""
    if raw is None:
        return None
    parts = raw.get("parts")
    if not isinstance(parts, list) or not parts or len(parts) > MAX_PARTS:
        raise DedupeRuleInvalid(f"parts must be a list of 1 to {MAX_PARTS} fields")
    if len(set(parts)) != len(parts):
        raise DedupeRuleInvalid("a part is named twice")
    for part in parts:
        if not isinstance(part, str):
            raise DedupeRuleInvalid("a part is not a text")
        if part in FIXED_PARTS:
            continue
        if part.startswith(VALUES_PREFIX) and _FIELD_KEY.fullmatch(part[len(VALUES_PREFIX) :]):
            continue
        raise DedupeRuleInvalid(f"part not allowed: {part}")
    on_duplicate = raw.get("on_duplicate", "ignore")
    if on_duplicate not in ON_DUPLICATE:
        raise DedupeRuleInvalid(f"on_duplicate must be one of: {', '.join(ON_DUPLICATE)}")
    extra = sorted(set(raw) - {"parts", "on_duplicate"})
    if extra:
        raise DedupeRuleInvalid(f"unknown setting: {', '.join(extra)}")
    return DedupeRule(tuple(parts), on_duplicate)


def value_part_keys(rule: DedupeRule) -> list[str]:
    """The data field keys the rule reads from ``values`` (to be checked as not personal data)."""
    return [p[len(VALUES_PREFIX) :] for p in rule.parts if p.startswith(VALUES_PREFIX)]


def _part(event: EventIn, part: str) -> str | None:
    if part == "event_type":
        return event.event_type
    if part == "status":
        return event.status
    if part == "subject.system":
        return event.subject.system
    if part == "subject.ident":
        return event.subject.ident
    if part == "occurred_at":
        return event.occurred_at.isoformat() if event.occurred_at else None
    key = part[len(VALUES_PREFIX) :]
    if key not in event.values or event.values[key] is None:
        return None
    return json.dumps(event.values[key], sort_keys=True, separators=(",", ":"), default=str)


def build_key(rule: DedupeRule, event: EventIn) -> str:
    """The ``dedupe_key`` of the event under the rule. The event type is always part of the hash, so
    two types never share a key even if the rule does not name it."""
    pieces = [f"event_type={event.event_type}"]
    for part in rule.parts:
        value = _part(event, part)
        if value is None:
            raise ApiError(
                422,
                "dedupe_field_missing",
                f"The event lacks a field the duplicate rule of its type uses: {part}",
            )
        pieces.append(f"{part}={value}")
    digest = hashlib.sha256("\n".join(pieces).encode("utf-8")).hexdigest()
    return f"{KEY_VERSION}:{digest}"


def correction_key(base: str, count: int) -> str:
    """The key of the ``count``-th repeat stored as a correction (the first event has ``base``)."""
    return f"{base}#{count + 1}"
