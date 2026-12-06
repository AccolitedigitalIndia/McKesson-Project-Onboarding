"""The state of one onboarding, as the controller is given it.

Plain data, read by the worker from the ``runtime`` tables and handed over. The library never
reads a table: given the same snapshot and the same state it always gives the same answer.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class DocumentState:
    """A current document of the onboarding."""

    signed: bool = False
    scan_status: str | None = None
    validation_status: str | None = None
    version_no: int = 0
    file_name: str | None = None


@dataclass(frozen=True)
class StepInstance:
    """A step instance that is saved (the latest run of a step of the onboarding scope)."""

    status: str  # not_started | started | waiting | done | needs_attention
    run_no: int = 1


@dataclass(frozen=True)
class TimerState:
    """A saved timer. ``source`` says what it watches: ``step:S06:1:3`` (step, run, action position)
    or ``clock:onboarding_time``. One row per source and kind; a repeating reminder keeps its row
    and moves ``due_at``."""

    source: str
    kind: str  # reminder | expiry
    due_at: datetime
    fired: int = 0  # how many times it has fired
    status: str = "pending"  # pending | done | cancelled
    step_code: str | None = None


@dataclass(frozen=True)
class ClockState:
    """An SLA clock of the onboarding: running from ``started_at`` until ``stopped_at``."""

    started_at: datetime
    stopped_at: datetime | None = None
    step_code: str | None = None  # the step whose event started it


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
    # The numbers the customer (the tenant) is known by, by type: ``{"hin": ("HIN0001",)}``.
    identifiers: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # The verified numbers of one child site (a HIN each site may have), by the account key, then
    # by type. The ones above are the customer's own. See ``identifier_for``.
    account_identifiers: Mapping[str, Mapping[str, tuple[str, ...]]] = field(default_factory=dict)
    # The ones not verified yet. They do not count for a condition (``identifier_present``), but an
    # action may send one (``{"identifier": "npi"}``): it is what we know, and asking the registry
    # is how it gets verified.
    unverified_identifiers: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # The saved step instances by step code: what the controller has already started or finished.
    step_instances: Mapping[str, StepInstance] = field(default_factory=dict)
    # The saved timers (every status, so a fired or cancelled one is not made again) and the SLA
    # clocks by clock key.
    timers: tuple[TimerState, ...] = ()
    clocks: Mapping[str, ClockState] = field(default_factory=dict)

    def identifier_for(self, account_key: str, id_type: str) -> tuple[str, str] | None:
        """The number to use for a child site: its own verified one, else the customer's.

        Returns ``(value, "account")`` or ``(value, "customer")``, or None if neither has one. A
        child site does not have to have a HIN of its own.
        """
        own = self.account_identifiers.get(account_key, {}).get(id_type)
        if own:
            return own[0], "account"
        customer = self.identifiers.get(id_type)
        if customer:
            return customer[0], "customer"
        return None
