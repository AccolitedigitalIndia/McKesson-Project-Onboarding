"""What bff-internal's `RunnerTasks` (apps/mckesson-onboard-bff-internal/src/app/cases/
runner_client.py) sends to the task API and reads back. The BFF's own tests run against a mock
runner; these pin the runner's side, so renaming a field here fails a test instead of the
release at run time."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.deps import ACTOR_HEADER, SCOPE_HEADER
from app.routes.tasks import AnswerOption, ApproveIn, TaskOut

# The body `RunnerTasks.answer` builds, with every optional part present.
BFF_APPROVE_BODY = {
    "actor": str(uuid.uuid4()),
    "answer": "cancel",
    "note": "customer withdrew",
    "values": {"legal_name": "x"},
    "owner_user_uid": str(uuid.uuid4()),
}
# What `to_task_record` reads from a task, and from each of its answer options.
BFF_TASK_KEYS = {
    "task_id", "onboarding_id", "step", "role", "user_type", "title", "status", "open_question",
    "outcome", "completed_by", "completed_at", "created_at", "answer_options",
}  # fmt: skip
BFF_ANSWER_KEYS = {"status", "label", "event", "requires_note", "ask_values", "ask_owner",
                   "owner_role"}  # fmt: skip


def test_the_headers_the_bff_sends_are_the_ones_the_runner_reads() -> None:
    assert (ACTOR_HEADER, SCOPE_HEADER) == ("X-Actor-Uid", "X-Tenant-Scope")


def test_the_approve_body_the_bff_builds_is_accepted() -> None:
    body = ApproveIn(**BFF_APPROVE_BODY)
    assert (
        body.answer == "cancel" and str(body.owner_user_uid) == BFF_APPROVE_BODY["owner_user_uid"]
    )


def test_the_approve_body_refuses_a_field_it_does_not_know() -> None:
    with pytest.raises(ValidationError):
        ApproveIn(**BFF_APPROVE_BODY, owner_id="x")  # extra=forbid: the BFF must not send it


def test_the_task_the_bff_reads_still_has_every_field_it_uses() -> None:
    assert BFF_TASK_KEYS <= set(TaskOut.model_fields)
    assert BFF_ANSWER_KEYS <= set(AnswerOption.model_fields)


def test_a_task_serialises_with_the_answer_event() -> None:
    task = TaskOut(
        task_id=uuid.uuid4(),
        onboarding_id=uuid.uuid4(),
        opportunity_id="006-1",
        step="S01",
        title="Sales review",
        context={},
        status="open",
        priority=1,
        due_at=None,
        completion_event_type=None,
        answer_options=[
            AnswerOption(status="release", label="Release", event="command_center.case.released")
        ],
        outcome=None,
        completed_by=None,
        completed_at=None,
        created_at=datetime.now(UTC),
    )
    dumped = task.model_dump(mode="json")
    assert BFF_TASK_KEYS <= set(dumped)
    assert dumped["answer_options"][0]["event"] == "command_center.case.released"
