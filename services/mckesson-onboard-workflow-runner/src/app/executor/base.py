"""The pieces every action sender is made of: its item, its payload and its interface.

The controller queues actions as ``runtime.outbox_action`` rows. A **sender** sends one kind of
action (``create_task``, ``call_adapter``, ``send_notice``). It is a class: it declares which
``ActionType`` it sends (``action_type``) and the model its payload must fit (``payload_model``),
and it does its work in ``send``. The factory (``factory.py``) builds one from a row: it picks the
class by the row's type and checks the row's payload against ``payload_model``, so a sender never
sees an unchecked payload.

The executor (``outbox.py``) owns what is the same for every kind: claiming a row, marking it done,
counting a failure, backing off, giving up. A sender only sends. If ``send`` raises, the executor
records a failed attempt and tries again later; a sender raises ``PermanentFailure`` when trying
again cannot help.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from mckesson_db.workflow_constants import ActionType
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from app.executor.services import ExecutorServices


class PermanentFailure(Exception):
    """The action cannot be sent however often it is tried (a payload that is not valid, say).

    The row goes straight to ``dead_letter``, and the controller is told through the inbox.
    """


class ValidationFailed(PermanentFailure):
    """The data the action works from is not valid. Trying again cannot mend it: someone has to
    correct the data first, and then replay the action.

    ``label`` is what is kept and shown (``ValidationFailed: contact_required, ...``): the codes
    of the problems, never a value (ADR-0005).
    """

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        self.label = "ValidationFailed: " + ", ".join(self.problems)
        super().__init__(self.label)


class VendorFailure(PermanentFailure):
    """An outside system cannot do what was asked, and asking again cannot change that (it refused
    the request, rejected our credentials, answered in a shape we cannot read, or may already have
    acted on a call that must not be repeated).

    Unlike a ``PermanentFailure`` for a mistake in our own configuration, the onboarding is told:
    a lookup answers ``error`` (see ``outbox._raise_failure_answer``). ``label`` is the class of the
    integration error and its short code (``PermanentError: http_400``), never a value.
    """

    def __init__(self, label: str) -> None:
        self.label = label
        super().__init__(label)


@dataclass(frozen=True)
class OutboxItem:
    """A claimed outbox row."""

    uid: uuid.UUID
    tenant_uid: uuid.UUID
    onboarding_case_uid: uuid.UUID
    workflow_step_instance_uid: uuid.UUID | None
    action_type: str
    payload: dict[str, Any]
    retry_count: int
    idempotency_key: str
    # how long the row has existed, and the outage note of its last deferral (see ``_defer``)
    age_seconds: float = 0.0
    last_error: str | None = None


@dataclass
class SendContext:
    """What a sender is given: the row, and the session of the transaction the executor will commit
    (or roll back) once the sender returns. Whatever the sender writes there and the row being
    marked ``done`` are saved together."""

    session: AsyncSession
    item: OutboxItem
    services: ExecutorServices


class ActionSender(ABC):
    """Sends one kind of action."""

    action_type: ClassVar[ActionType]
    payload_model: ClassVar[type[BaseModel]]
    # True while the sender calls nothing outside (a placeholder for the real one). A sender that
    # is not a mock and calls an outside system must pass ``ctx.item.idempotency_key``.
    is_mock: ClassVar[bool] = False
    # True when everything the sender writes goes through ``ctx.session`` (rolled back with the
    # send), so a retry cannot act twice outside.
    writes_only_own_transaction: ClassVar[bool] = False

    def __init__(self, payload: BaseModel) -> None:
        self.payload = payload

    @abstractmethod
    async def send(self, ctx: SendContext) -> None:
        """Send the action. Safe to call again for the same row: a retry must not do it twice.

        A sender that calls an outside system MUST pass ``ctx.item.idempotency_key`` to it (the
        adapter sender does; the other senders that exist today are mocks and call nothing, each
        marked with its ``TODO``). The send timeout (``EXECUTOR_SEND_TIMEOUT_SECONDS``) cancels a
        slow send mid-way and the row is retried: without the key the outside system would act
        twice. A real sender is not finished until it does this, and until its work goes through
        ``ctx.session`` only (the cancellation rolls that back), it must tolerate a cancel at any
        ``await``."""
