"""SLA rules: the object an author writes, and the actions it becomes."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from app import sla_rules
from app.sla_rules import SlaRule

TASK = {
    "kind": "task",
    "role": "onboarding.specialist",
    "user_type": "internal",
    "title": "Follow up",
}


def rule(**over: Any) -> SlaRule:
    body: dict[str, Any] = {
        "start_event": "okta.invitation.sent",
        "reminder": {"after": "48 hours", "respond": TASK},
        "expiry": {"after": "72 hours", "counts_from": "reminder", "respond": TASK},
    }
    return SlaRule.model_validate({**body, **over})


def test_a_reminder_and_an_expiry_become_four_actions_in_order() -> None:
    actions = sla_rules.expand("S05", "invitation", rule())
    assert [(a["fires_when"], a["action_type"], a["params"]["part"]) for a in actions] == [
        ("on_event", "schedule_event", "reminder_schedule"),
        ("on_event", "create_task", "reminder_response"),
        ("on_event", "schedule_event", "expiry_schedule"),
        ("on_event", "create_task", "expiry_response"),
    ]
    reminder_due = "workflow.timer.s05_invitation.reminder_due"
    expiry_due = "workflow.timer.s05_invitation.expiry_due"
    assert actions[0]["params"]["when"] == {"event_seen": "okta.invitation.sent"}
    assert actions[0]["params"]["event"] == reminder_due
    assert actions[1]["params"]["when"] == {"event_seen": reminder_due}
    # counted from the reminder: the expiry is scheduled when the reminder event arrives
    assert actions[2]["params"]["when"] == {"event_seen": reminder_due}
    assert actions[2]["params"]["event"] == expiry_due
    assert actions[3]["params"]["when"] == {"event_seen": expiry_due}
    assert all(a["params"]["rule"] == "invitation" for a in actions)
    assert [a["params"].get("role") for a in actions] == [None, "onboarding.specialist"] * 2
    assert [a["params"].get("user_type") for a in actions] == [None, "internal"] * 2


def test_a_rule_that_starts_with_the_step_schedules_on_start() -> None:
    actions = sla_rules.expand("S02", "late", rule(start_event=None))
    assert actions[0]["fires_when"] == "on_start" and "when" not in actions[0]["params"]


def test_an_expiry_that_counts_from_the_start_does_not_wait_for_the_reminder() -> None:
    body = rule()
    body = body.model_copy(
        update={"expiry": body.expiry.model_copy(update={"counts_from": "start"})}  # type: ignore[union-attr]
    )
    actions = sla_rules.expand("S05", "invitation", body)
    assert actions[2]["params"]["when"] == {"event_seen": "okta.invitation.sent"}


def test_a_notice_response_names_a_template_and_an_audience() -> None:
    notice = {"kind": "notice", "template": "outstanding_items", "audience": "customer"}
    actions = sla_rules.expand(
        "S06", "nudge", rule(expiry=None, reminder={"after": "3 days", "respond": notice})
    )
    assert [a["action_type"] for a in actions] == ["schedule_event", "send_notice"]
    assert actions[1]["template"] == "outstanding_items" and actions[1]["audience"] == "customer"
    assert "role" not in actions[1]["params"]


def test_the_calendar_is_carried_to_the_schedule() -> None:
    cal = {"after": "2 days", "calendar": "mckesson_business", "respond": TASK}
    actions = sla_rules.expand("S06", "late", rule(expiry=None, reminder=cal))
    assert actions[0]["params"]["calendar"] == "mckesson_business"


def test_the_event_types_the_rule_needs() -> None:
    assert [t for t, _ in sla_rules.events("S05", "invitation", rule())] == [
        "workflow.timer.s05_invitation.reminder_due",
        "workflow.timer.s05_invitation.expiry_due",
    ]
    assert (
        len(
            sla_rules.events(
                "S05", "x", rule(reminder=None, expiry={"after": "1 day", "respond": TASK})
            )
        )
        == 1
    )


def test_a_rule_reads_back_as_it_was_written() -> None:
    written = rule()
    saved = [{**a, "params": a["params"]} for a in sla_rules.expand("S05", "invitation", written)]
    assert SlaRule.model_validate(sla_rules.read_back(saved)) == written


def test_a_start_with_the_step_and_a_calendar_read_back_too() -> None:
    written = rule(
        start_event=None,
        reminder={"after": "1 day", "calendar": "mckesson_business", "respond": TASK},
    )
    saved = list(sla_rules.expand("S02", "late", written))
    assert SlaRule.model_validate(sla_rules.read_back(saved)) == written


@pytest.mark.parametrize(
    "bad",
    [
        {"reminder": None, "expiry": None},
        {"reminder": None},  # an expiry that counts from a reminder that is not there
        {"reminder": {"after": "soon", "respond": TASK}},
        {"reminder": {"after": "2 months", "respond": TASK}},
        {
            "reminder": {"after": "1 day", "respond": {"kind": "task", "role": "r", "title": "t"}}
        },  # no user type
        {"reminder": {"after": "1 day", "respond": {"kind": "notice", "template": "t"}}},
        {"reminder": {"after": "1 day", "respond": {**TASK, "template": "t"}}},
        {"start_event": "NotAnEvent"},
        {"surprise": 1},
    ],
)
def test_a_rule_with_a_wrong_shape_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        rule(**bad)
