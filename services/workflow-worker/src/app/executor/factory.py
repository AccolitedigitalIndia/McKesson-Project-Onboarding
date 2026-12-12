"""The factory that builds a sender from an outbox row.

The same shape as ``runtime/actions/factory.py`` (the prerequisite actions): the class registered
for the row's ``action_type``, the row's payload checked against that class's ``payload_model``,
an instance holding the checked payload. The factory is an object: the app owns one, tests build
their own, and a new kind of action is a class plus one ``register`` call. Nothing else changes.

``types`` is what the executor may claim. A row of a kind with no sender (the adapters and notices
are not written yet) is **left pending**, untouched: it is not claimed, and it does not use up
attempts. When its sender is registered, the executor finds it.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, TypeVar

from mckesson_db.workflow_constants import ActionType
from pydantic import ValidationError

from app.executor.base import ActionSender, PermanentFailure

S = TypeVar("S", bound=ActionSender)


class SenderFactory:
    def __init__(self, senders: Iterable[type[ActionSender]] = ()) -> None:
        self._registry: dict[ActionType, type[ActionSender]] = {}
        for sender in senders:
            self.register(sender)

    def register(self, sender: type[S]) -> type[S]:
        """Make this class the one that sends its ``action_type``. Returns the class, so it also
        works as a decorator. A type has one sender: registering a second is a mistake."""
        kind = sender.action_type
        if kind in self._registry:
            raise ValueError(f"{kind.value} already has a sender: {self._registry[kind].__name__}")
        self._registry[kind] = sender
        return sender

    @property
    def senders(self) -> dict[ActionType, type[ActionSender]]:
        """The registered sender classes by action type (a copy)."""
        return dict(self._registry)

    @property
    def types(self) -> frozenset[ActionType]:
        """The kinds of action that can be sent."""
        return frozenset(self._registry)

    def create(self, action_type: str, payload: dict[str, Any]) -> ActionSender:
        """The sender for a row, ready to ``send``. ``PermanentFailure`` if there is none, or the
        payload does not fit (the message names the fields, never their values)."""
        sender = self._registry.get(ActionType(action_type))
        if sender is None:
            raise PermanentFailure(f"no sender for {action_type}")
        try:
            checked = sender.payload_model.model_validate(payload)
        except ValidationError as exc:
            fields = sorted({".".join(str(p) for p in e["loc"]) or "payload" for e in exc.errors()})
            raise PermanentFailure(f"payload not valid: {', '.join(fields)}") from None
        return sender(checked)


def default_factory() -> SenderFactory:
    """The factory with every sender that is written."""
    from app.executor.senders.adapter import CallAdapterSender
    from app.executor.senders.credit_application import CreateCreditApplicationSender
    from app.executor.senders.credit_package import SendCreditPackageSender
    from app.executor.senders.invite import InviteUserSender
    from app.executor.senders.notice import SendNoticeSender
    from app.executor.senders.schedule_event import ScheduleEventSender
    from app.executor.senders.task import CreateTaskSender

    return SenderFactory(
        [
            CreateTaskSender,
            CallAdapterSender,
            InviteUserSender,
            SendNoticeSender,
            CreateCreditApplicationSender,
            SendCreditPackageSender,
            ScheduleEventSender,
        ]
    )
