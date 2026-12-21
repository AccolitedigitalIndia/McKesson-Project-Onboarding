"""What an action's progress says in the Workflow Test Console: words, not the delivery status."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.console.service import progress_of
from app.repository.view import OutboxRow


def row(
    status: str,
    action_type: str = "create_task",
    task_status: str | None = None,
    task_outcome: str | None = None,
    what: str = "x",
) -> OutboxRow:
    return OutboxRow(
        uid=uuid.uuid4(),
        step_code="S02",
        action_type=action_type,
        what=what,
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
        # delivered, but the work it created is not finished: this is what "done" used to hide
        (row("done", task_status="open"), "task open"),
        (row("done", "invite_user", task_status="open"), "waiting for you"),
        (row("done", task_status="in_progress"), "task open"),
        (row("done", "call_adapter", task_status="open"), "waiting for your answer"),
        (row("done", task_status="done", task_outcome="approved"), "task done: approved"),
        (row("done", "call_adapter", task_status="done", task_outcome="found"), "task done: found"),
        (row("done", task_status="done"), "task done"),
        (row("done", task_status="cancelled"), "task cancelled"),
        (row("cancelled", "schedule_event"), "cancelled"),
        (row("done", "call_adapter", what="hibcc.lookup"), "system called"),
        # S01's own operations call no outside system: say what they did
        (row("done", "call_adapter", what="onboard.create_user"), "records created"),
        (row("done", "call_adapter", what="onboard.record_start_values"), "records created"),
        (row("done", "call_adapter", what="onboard.init_wf"), "workflow initialised"),
        (row("done", "call_adapter", what="onboard.start_wf"), "workflow started"),
        (
            row("done", "call_adapter", what="onboard.validate_records"),
            "records checked: all valid",
        ),
        (row("done", "send_notice"), "sent"),
        (row("sent", "invite_user"), "sent"),
    ],
)
def test_progress_says_what_happened_not_just_that_it_was_delivered(
    given: OutboxRow, expected: str
) -> None:
    assert progress_of(given) == expected


def test_s01s_own_operations_are_described_as_what_they_do_not_as_a_request_to_a_system() -> None:
    from app.adapters.onboarding import ENTITY_OPERATIONS
    from app.console.service import describe_action

    for operation in ENTITY_OPERATIONS:
        text = describe_action("call_adapter", operation.key, "onboard")
        assert not text.startswith("Ask "), operation.key
    assert describe_action("call_adapter", "onboard.record_start_identifiers", "onboard") == (
        "Save the identifier numbers from the request, such as the NPI (not yet verified)"
    )
    assert describe_action("call_adapter", "hibcc.lookup", "hibcc") == "Ask HIBCC to lookup"
