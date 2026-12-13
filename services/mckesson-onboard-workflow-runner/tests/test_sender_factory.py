"""The sender factory: a class per kind of action, built from a row's type and payload."""

from __future__ import annotations

import pytest
from mckesson_db.workflow_constants import ActionType
from pydantic import BaseModel

from app.executor.base import ActionSender, PermanentFailure, SendContext
from app.executor.factory import SenderFactory, default_factory


class NoticePayload(BaseModel):
    template: str


class FakeNotice(ActionSender):
    action_type = ActionType.SEND_NOTICE
    payload_model = NoticePayload
    payload: NoticePayload

    async def send(self, ctx: SendContext) -> None:
        return None


class OtherNotice(FakeNotice):
    pass


def test_a_registered_sender_is_built_from_a_checked_payload() -> None:
    factory = SenderFactory([FakeNotice])
    sender = factory.create("send_notice", {"template": "t1"})
    assert isinstance(sender, FakeNotice)
    assert sender.payload == NoticePayload(template="t1")


def test_the_factory_knows_the_kinds_it_can_send() -> None:
    assert SenderFactory().types == frozenset()
    assert SenderFactory([FakeNotice]).types == frozenset({ActionType.SEND_NOTICE})


def test_a_kind_can_have_only_one_sender() -> None:
    factory = SenderFactory([FakeNotice])
    with pytest.raises(ValueError, match="send_notice already has a sender: FakeNotice"):
        factory.register(OtherNotice)


def test_register_works_as_a_decorator_and_returns_the_class() -> None:
    factory = SenderFactory()
    assert factory.register(FakeNotice) is FakeNotice
    assert factory.types == frozenset({ActionType.SEND_NOTICE})


def test_a_kind_with_no_sender_is_a_permanent_failure() -> None:
    with pytest.raises(PermanentFailure, match="no sender for call_adapter"):
        SenderFactory([FakeNotice]).create("call_adapter", {})


def test_a_payload_that_does_not_fit_names_the_fields_and_never_the_values() -> None:
    with pytest.raises(PermanentFailure) as caught:
        SenderFactory([FakeNotice]).create("send_notice", {"template": 7, "secret": "dr.patel@x"})
    assert "template" in str(caught.value)
    assert "dr.patel" not in str(caught.value) and "7" not in str(caught.value)
    with pytest.raises(PermanentFailure, match="payload not valid: template"):
        SenderFactory([FakeNotice]).create("send_notice", {})


def test_the_default_factory_has_the_senders_that_are_written() -> None:
    assert default_factory().types == frozenset(
        {
            ActionType.CREATE_TASK,
            ActionType.CALL_ADAPTER,
            ActionType.INVITE_USER,
            ActionType.SEND_NOTICE,
            ActionType.CREATE_CREDIT_APPLICATION,
            ActionType.SEND_CREDIT_PACKAGE,
            ActionType.SCHEDULE_EVENT,
        }
    )
