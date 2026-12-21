"""The status rules of the case action door, without a database (the route: itests)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from authz_core import declaration_of
from structlog.testing import capture_logs

from app.deps import Actor
from app.errors import ApiError
from app.routes import case_actions
from app.routes.case_actions import _status_refusal, case_action, effective_status


@pytest.mark.parametrize(
    ("status", "wanted", "effective"),
    [
        ("active", None, "active"),
        ("active", "on_hold", "on_hold"),  # a hold accepted, not applied yet
        ("on_hold", "active", "active"),  # a resume accepted, not applied yet
        ("active", "cancelled", "cancelled"),
        ("on_hold", "cancelled", "cancelled"),
        ("cancelled", "active", "cancelled"),  # a late resume is ignored by the controller
        ("complete", "cancelled", "complete"),
        ("postponed", "on_hold", "postponed"),
    ],
)
def test_the_status_counted_is_the_one_the_controller_will_apply(
    status: str, wanted: str | None, effective: str
) -> None:
    assert effective_status(status, wanted) == effective


@pytest.mark.parametrize(
    ("action", "status", "refused"),
    [
        ("hold", "active", None),
        ("hold", "on_hold", "case_not_active"),
        ("hold", "cancelled", "case_not_active"),
        ("resume", "on_hold", None),
        ("resume", "active", "case_not_on_hold"),
        ("cancel", "active", None),
        ("cancel", "on_hold", None),
        ("cancel", "cancelled", "case_closed"),
        ("cancel", "complete", "case_closed"),
    ],
)
def test_an_action_applies_only_to_its_statuses(
    action: str, status: str, refused: str | None
) -> None:
    found = _status_refusal(action, status)
    assert (found[0] if found else None) == refused


def test_the_route_admits_only_the_staff_bff() -> None:
    declaration = declaration_of(case_action)
    assert declaration is not None and declaration.callers == ("bff-internal",)


async def test_a_refused_task_answer_logs_who_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    """The approve_task pass-through logs the refusal with the user, as ``_refuse`` does."""
    case_id, task_id, me = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    class _Result:
        def scalar_one_or_none(self) -> uuid.UUID:
            return case_id

        def one(self) -> tuple[str, None]:
            return ("active", None)

    class _Session:
        async def execute(self, *args: Any, **kwargs: Any) -> _Result:
            return _Result()

    async def refused(**kwargs: Any) -> None:
        raise ApiError(409, "task_closed", "The task is closed")

    monkeypatch.setattr(case_actions, "approve_task", refused)
    body = case_actions.CaseActionIn(action="answer_task", task_id=task_id, answer="ok")
    with capture_logs() as logs, pytest.raises(ApiError):
        await case_actions._answer_task(
            case_id,
            body,
            object(),
            _Session(),
            object(),
            Actor(uid=me),  # type: ignore[arg-type]
        )
    [line] = [x for x in logs if x["event"] == "case_action_refused"]
    assert line["reason"] == "task_closed"
    assert line["user_id"] == str(me)
    assert line["task_id"] == str(task_id)


class _NoWrites:
    """A session that refuses to be used: the action must be refused before any database work."""

    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("nothing may be read or written")

    async def commit(self) -> None:
        raise AssertionError("nothing may be written")


async def test_a_resume_with_a_note_is_refused_and_writes_nothing() -> None:
    """The resume event keeps no note: one sent would be lost, so it is refused (422)."""
    body = case_actions.CaseActionIn(action="resume", note="back from vacation")
    with capture_logs() as logs, pytest.raises(ApiError) as refused:
        await case_actions._change_status(
            uuid.uuid4(),
            body,
            object(),  # type: ignore[arg-type]
            _NoWrites(),  # type: ignore[arg-type]
            None,
        )
    assert (refused.value.status_code, refused.value.code) == (422, "note_not_allowed")
    [line] = [x for x in logs if x["event"] == "case_action_refused"]
    assert line["reason"] == "note_not_allowed" and line["action"] == "resume"


@pytest.mark.parametrize(
    ("status", "wanted"),
    [("cancelled", None), ("complete", None), ("active", "cancelled"), ("on_hold", "cancelled")],
)
async def test_a_task_of_a_closed_case_is_not_answered(
    monkeypatch: pytest.MonkeyPatch, status: str, wanted: str | None
) -> None:
    """Cancelled or complete, or a cancel accepted and not applied yet: 409 ``case_closed``, and
    ``approve_task`` is not called."""
    case_id, task_id = uuid.uuid4(), uuid.uuid4()

    class _Result:
        def scalar_one_or_none(self) -> uuid.UUID:
            return case_id

        def one(self) -> tuple[str, str | None]:
            return (status, wanted)

    class _Session:
        async def execute(self, *args: Any, **kwargs: Any) -> _Result:
            return _Result()

    async def never(**kwargs: Any) -> None:
        raise AssertionError("approve_task must not be called")

    monkeypatch.setattr(case_actions, "approve_task", never)
    body = case_actions.CaseActionIn(action="answer_task", task_id=task_id, answer="ok")
    with pytest.raises(ApiError) as refused:
        await case_actions._answer_task(
            case_id,
            body,
            object(),  # type: ignore[arg-type]
            _Session(),  # type: ignore[arg-type]
            object(),  # type: ignore[arg-type]
            None,
        )
    assert (refused.value.status_code, refused.value.code) == (409, "case_closed")
