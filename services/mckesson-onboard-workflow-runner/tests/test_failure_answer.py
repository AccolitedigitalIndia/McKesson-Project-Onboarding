"""A call that failed for good answers ``error`` through the event door (ADR-0011 D10).

Unit level: the database and the intake are replaced, so only the decision is under test (the real
path is ``itests/test_adapter_failure_answer.py``). Every lookup that models its failure answers,
the simulated ones included: that is intended, so a dead-lettered lookup reaches the workflow's
rules whichever mode it ran in.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.adapters.factory import default_adapters
from app.clients import ServiceClients
from app.executor import outbox
from app.executor.senders.adapter import answer_text


class _Nested:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: object) -> bool:
        return False


class _Session:
    def begin_nested(self) -> _Nested:
        return _Nested()


def _item(operation: str, action_type: str = "call_adapter") -> Any:
    return SimpleNamespace(
        uid=uuid4(),
        onboarding_case_uid=uuid4(),
        action_type=action_type,
        payload={"operation": operation},
    )


@pytest.fixture
def intake(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    calls: list[Any] = []

    async def accept_event(repo: object, event: Any, factory: object, **kwargs: Any) -> None:
        calls.append((event, kwargs))

    monkeypatch.setattr(outbox, "accept_event", accept_event)
    monkeypatch.setattr(outbox, "IntakeRepository", lambda session: object())
    return calls


def _services(mode: str) -> Any:
    return SimpleNamespace(
        adapters=default_adapters(mode, ServiceClients.unconnected()), event_actions=None
    )


async def test_a_simulated_lookup_that_failed_for_good_answers_error(intake: list[Any]) -> None:
    item = _item("hibcc.lookup")
    await outbox._raise_failure_answer(_Session(), item, _services("simulated"))  # type: ignore[arg-type]
    assert len(intake) == 1
    event, kwargs = intake[0]
    assert event.status == "error" and event.dedupe_key == f"adapter:{item.uid}:failed"
    assert list(event.values.values()) == [True]
    assert kwargs["description"] == answer_text("hibcc.lookup", "error")


async def test_an_operation_whose_failure_is_not_modelled_answers_nothing(
    intake: list[Any],
) -> None:
    item = _item("no.such_operation")
    await outbox._raise_failure_answer(_Session(), item, _services("simulated"))  # type: ignore[arg-type]
    assert intake == []


async def test_an_action_that_is_not_an_adapter_call_answers_nothing(intake: list[Any]) -> None:
    item = _item("hibcc.lookup", action_type="send_email")
    await outbox._raise_failure_answer(_Session(), item, _services("simulated"))  # type: ignore[arg-type]
    assert intake == []


async def test_a_refused_answer_never_stops_the_failure_being_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refuse(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the database is down")

    monkeypatch.setattr(outbox, "accept_event", refuse)
    monkeypatch.setattr(outbox, "IntakeRepository", lambda session: object())
    await outbox._raise_failure_answer(_Session(), _item("hibcc.lookup"), _services("simulated"))  # type: ignore[arg-type]
