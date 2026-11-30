"""The pieces every adapter operation is made of.

An **adapter** is an outside system (LexisNexis, HIBCC, NPI, Okta, DocuSign ...). An **operation**
is one thing we ask it, named ``<adapter>.<operation>`` exactly as the snapshot names it
(``hibcc.lookup``). An operation is a class: it declares its ``key``, the model its inputs must fit
(``inputs_model``), and what happens with its answer, and it does its work in ``call``.

It talks to its system through a **client**, handed in by the factory. The operation knows what to
ask and how to read the answer; the client knows how to reach the system (an HTTP call, a queue, or
a simulation). So the real HIBCC is a new client, and nothing else changes.

What the answer becomes is declared, not coded in the sender:

* ``response_event``: the event the answer is raised as (``adapters.lookup.responded``), through
  the same door as every event, with the outcome as its ``status``. ``None``: nothing to report.
* ``result_field``: the data field the answer is recorded in (``hibcc_result``).
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal, Protocol

from pydantic import BaseModel

# TODO(adapter): ``error`` is allowed (the event takes it) but nothing returns it yet. Decide when
# a system's answer is an ``error`` rather than a failed call to retry, and what it does.
Outcome = Literal["found", "not_found", "error", "passed", "failed"]


class AdapterError(Exception):
    """The outside system could not answer now (a timeout, an outage). The executor tries again."""


@dataclass(frozen=True)
class AdapterContext:
    """Whose onboarding the call is for. A real system may ignore it; a simulation can use it."""

    tenant_uid: uuid.UUID
    tenant_code: str
    onboarding_case_uid: uuid.UUID


@dataclass(frozen=True)
class AdapterResult:
    """What the system said. ``found`` and ``not_found`` are both answers; ``error`` is an answer
    that says the system could not look the subject up."""

    outcome: Outcome
    data: dict[str, Any] = field(default_factory=dict)
    # Numbers of the customer the answer gives, type -> value (a HIN). They are raised with the
    # answer and recorded for the tenant by the event's ``record_identifier`` action.
    identifiers: dict[str, str] = field(default_factory=dict)


class LookupClient(Protocol):
    """How a lookup system is reached. ``None`` means it has no such subject."""

    async def lookup(
        self, system: str, query: Mapping[str, Any], *, tenant_code: str
    ) -> dict[str, Any] | None: ...


class HinRequestClient(Protocol):
    """How a HIN is requested from HIBCC. The HIN itself comes later, as an event."""

    async def request_hin(
        self, query: Mapping[str, Any], *, tenant_code: str
    ) -> dict[str, Any]: ...


class AdapterOperation(ABC):
    """One thing we ask an outside system."""

    key: ClassVar[str]
    inputs_model: ClassVar[type[BaseModel]]
    response_event: ClassVar[str | None] = None
    result_field: ClassVar[str | None] = None

    def __init__(self, inputs: BaseModel, client: Any) -> None:
        self.inputs = inputs
        self.client = client

    def event_data(self) -> dict[str, str]:
        """What the answer event carries besides the status and the result (a document type)."""
        return {}

    @abstractmethod
    async def call(self, ctx: AdapterContext) -> AdapterResult:
        """Ask the system. Raise ``AdapterError`` if it cannot answer now."""
