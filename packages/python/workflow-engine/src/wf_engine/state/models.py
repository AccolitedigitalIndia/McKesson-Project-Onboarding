"""The state of one onboarding, as the controller is given it.

Plain data, read by the worker from the ``runtime`` tables and handed over. The library never
reads a table: given the same snapshot and the same state it always gives the same answer.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class DocumentState:
    """A current document of the onboarding."""

    signed: bool = False
    scan_status: str | None = None
    validation_status: str | None = None


@dataclass(frozen=True)
class OnboardingState:
    """What is true of the onboarding now.

    ``values`` are the current value of each data field, by field key. ``value_statuses`` is the
    validation status of each of them. ``decisions`` is the outcome of the current decision of each
    kind. ``events_seen`` is the type of every event recorded for the onboarding, handled or not.
    """

    values: Mapping[str, Any] = field(default_factory=dict)
    value_statuses: Mapping[str, str] = field(default_factory=dict)
    decisions: Mapping[str, str] = field(default_factory=dict)
    events_seen: frozenset[str] = frozenset()
    documents: Mapping[str, DocumentState] = field(default_factory=dict)
    exists: bool = True  # the onboarding record exists
    # Facts about the onboarding itself that an action payload may use (actions.CASE_ATTRIBUTES).
    attributes: Mapping[str, Any] = field(default_factory=dict)
