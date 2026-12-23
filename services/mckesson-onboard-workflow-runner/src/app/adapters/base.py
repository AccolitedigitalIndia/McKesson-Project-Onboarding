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
from sqlalchemy.ext.asyncio import AsyncSession

# TODO(adapter): ``error`` is allowed (the event takes it) but nothing returns it yet. Decide when
# a system's answer is an ``error`` rather than a failed call to retry, and what it does.
Outcome = Literal[
    "found",
    "not_found",
    "error",
    "passed",
    "failed",
    "created",
    "satisfied",
    "not_satisfied",
    "classified",
    "sent",
    "ignored",
    "valid",
    "invalid",
    "free_domain",
]


# Who the human tasks that stand in for an outside system are for (see ``HumanTask``): whoever
# plays the system's part in a test. This is not a role of ``onboard.auth_group``: nobody holds it,
# so no person's list has these tasks, and only the Workflow Test Console shows them (as "Needs your
# choice"). Nothing in a workflow definition sends work to it. In production the system answers
# and none exist.
ADAPTER_ROLE, ADAPTER_USER_TYPE = "simulated_systems", "internal"


class AdapterError(Exception):
    """The outside system could not answer now (a timeout, an outage). The executor tries again."""


class VendorUnavailable(AdapterError):
    """A real system could not answer now. ``label`` is the class of the integration error and its
    short code (``RetryableError: http_503``), kept as the row's ``last_error``; never a value."""

    def __init__(self, label: str) -> None:
        self.label = label
        super().__init__(label)


@dataclass(frozen=True)
class AdapterContext:
    """Whose onboarding the call is for. A real system may ignore it; a simulation can use it."""

    tenant_uid: uuid.UUID
    tenant_code: str
    onboarding_case_uid: uuid.UUID
    # The sender's database session, in its transaction. Only for an operation that writes our own
    # records (the onboarding's entities, see ``adapters/onboarding.py``): an outside system never
    # needs it. TODO(service): goes away when those operations call their microservices.
    session: AsyncSession | None = None
    # The outbox row's idempotency key. A real client sends it to the outside system (an
    # ``Idempotency-Key`` header or the system's own field) so an attempt that is repeated, after a
    # timeout or a re-claim, is applied once. A simulation ignores it.
    idempotency_key: str | None = None
    # From ``config.adapter_operation.idempotent``: whether calling again does no harm. A real
    # client passes it on, so a lost answer is repeated only when it is true (ADR-0011 D4).
    idempotent: bool = False


@dataclass(frozen=True)
class AdapterResult:
    """What the system said. ``found`` and ``not_found`` are both answers; ``error`` is an answer
    that says the system could not look the subject up."""

    outcome: Outcome
    data: dict[str, Any] = field(default_factory=dict)
    # Numbers of the customer the answer gives, type -> value (a HIN). They are raised with the
    # answer and recorded for the tenant by the event's ``record_identifier`` action.
    identifiers: dict[str, str] = field(default_factory=dict)
    # What the answer was about, in words, for the inbox line ("values: address, legal_name").
    # Keys and counts only: never a value (ADR-0005).
    note: str = ""


@dataclass(frozen=True)
class HumanOption:
    """One answer a person can give in place of the outside system."""

    status: str  # the status the response event is raised with (found, passed ...)
    label: str
    # what the answer records, data field key -> value (the result of a lookup)
    values: dict[str, Any] = field(default_factory=dict)
    # numbers the answer gives, type -> value, fixed by the operation (the NPI that is confirmed)
    identifiers: dict[str, str] = field(default_factory=dict)
    # numbers the person must type in to give this answer (the HIN HIBCC holds)
    ask_identifiers: tuple[str, ...] = ()
    # the result field (``npi_result``) the person may give the data the system returned for, as a
    # JSON object: it is recorded under ``data`` in that result, next to ``found``
    ask_data: str | None = None


@dataclass(frozen=True)
class HumanTask:
    """The task a person does in place of an outside system, so a tester decides the answer.

    **Hard-coded in the adapter, on purpose.** It is not an action of any step: the workflow
    definition does not know it exists. It exists only while the adapters run in ``manual`` mode,
    where the executor raises it instead of calling the (simulated) system. Approving it with an
    answer raises the operation's ``response_event``, exactly as the system's answer would have.

    TODO(adapter): remove each operation's task when its real system is connected.
    """

    title: str
    context: dict[str, Any]
    options: tuple[HumanOption, ...]

    def answer(self) -> dict[str, Any]:
        """The shape stored on the task (``runtime.task.answer``)."""
        return {
            "options": [
                {
                    "status": o.status,
                    "label": o.label,
                    "values": o.values,
                    "identifiers": o.identifiers,
                    "ask_identifiers": list(o.ask_identifiers),
                    "ask_data": o.ask_data,
                }
                for o in self.options
            ]
        }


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
    # True until the operation is real: it is simulated, so the Test Console highlights it. An
    # operation that writes real records (S01's ``onboard.*``) sets it False. A new operation is
    # a mock until someone says otherwise.
    mock: ClassVar[bool] = True
    # True for a lookup the executor times out and tries once more (see the adapter sender).
    # What still does not answer ends as ``not_enriched()``. Only an operation that can be asked
    # twice may be timed: a request that creates something (a HIN, an account) is not.
    timed: ClassVar[bool] = False

    def __init__(self, inputs: BaseModel, client: Any) -> None:
        self.inputs = inputs
        self.client = client

    def not_enriched(self) -> AdapterResult:
        """The answer of a timed operation whose system did not answer in time, even on the second
        try: a marker in place of the result, so the case goes on to Sales review (flow v2.1: "No
        dead end"). The value is exactly this: the workflow's facts compare it as a whole."""
        return AdapterResult("ignored", {"not_enriched": True})

    @classmethod
    def failed_field(cls) -> str | None:
        """The data field that says "this call failed" (``npi_failed``, for ``npi_result``), or None
        for an operation whose failure the workflow does not model. When a real call fails for
        good, the answer ``error`` is raised with this field set, and the workflow's rules take it
        from there (a task for the team lead)."""
        field = cls.result_field
        if field is not None and field.endswith("_result"):
            return field[: -len("_result")] + "_failed"
        return None

    def event_data(self) -> dict[str, str]:
        """What the answer event carries besides the status and the result (a document type)."""
        return {}

    def human_task(self, ctx: AdapterContext) -> HumanTask | None:
        """The task a person does in place of this operation in ``manual`` mode, or None.

        None (the default): the operation makes no decision, so there is nothing for a person to
        choose (a request that is only accepted).
        """
        return None

    @abstractmethod
    async def call(self, ctx: AdapterContext) -> AdapterResult:
        """Ask the system. Raise ``AdapterError`` if it cannot answer now."""
