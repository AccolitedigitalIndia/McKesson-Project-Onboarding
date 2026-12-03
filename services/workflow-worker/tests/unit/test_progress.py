"""What an action's progress says in the Workflow Runner: words, not the delivery status."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.repository.view import OutboxRow
from app.testui.service import progress_of


def row(
    status: str,
    action_type: str = "create_task",
    task_status: str | None = None,
    task_outcome: str | None = None,
) -> OutboxRow:
    return OutboxRow(
        uid=uuid.uuid4(),
        step_code="S02",
        action_type=action_type,
        what="x",
        goes_to="y",
        status=status,
        created_at=datetime.now(UTC),
        error=None,
        task_status=task_status,
        task_outcome=task_outcome,
    )


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (row("pending"), "waiting to be sent"),
        (row("processing"), "being sent"),
        (row("failed"), "failed, will be tried again"),
        (row("dead_letter"), "gave up"),
        # delivered, but the work it made is not finished: this is what "done" used to hide
        (row("done", task_status="open"), "task open"),
        (row("done", task_status="in_progress"), "task open"),
        (row("done", "call_adapter", task_status="open"), "waiting for your answer"),
        (row("done", task_status="done", task_outcome="approved"), "task done: approved"),
        (row("done", "call_adapter", task_status="done", task_outcome="found"), "task done: found"),
        (row("done", task_status="done"), "task done"),
        (row("done", task_status="cancelled"), "task cancelled"),
        (row("done", "call_adapter"), "call made"),
        (row("done", "send_notice"), "sent"),
        (row("sent", "invite_user"), "sent"),
    ],
)
def test_progress_says_what_happened_not_just_that_it_was_delivered(
    given: OutboxRow, expected: str
) -> None:
    assert progress_of(given) == expected
