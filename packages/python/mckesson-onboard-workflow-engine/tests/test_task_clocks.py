"""Task clocks: the definition, its expansion into ordinary actions, and the way back."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from workflow_engine import task_clocks as tc
from workflow_engine.actions import params_problems
from workflow_engine.snapshot.models import Action

TASK: dict[str, Any] = {
    "fires_when": "on_event",
    "params": {
        "title": "Sales review",
        "role": "bd.sales_ae",
        "user_type": "internal",
        "when": {"fact": "sales_review_needed"},
        "answers": [{"status": "release", "label": "Release", "event": "x.y"}],
    },
}


def _actions(spec: dict[str, Any]) -> list[Action]:
    return [
        Action(
            position=i + 1,
            fires_when=a["fires_when"],
            action_type=a["action_type"],
            params=a["params"],
        )
        for i, a in enumerate(spec["actions"])
    ]


class _AnyText:  # a tiny matcher: any text
    def __eq__(self, other: object) -> bool:
        return isinstance(other, str)


def test_the_default_escalation_is_a_team_lead_task_that_can_cancel_the_case() -> None:
    clock = tc.TaskClock(task_position=3, after="48 hours")
    spec = tc.expand("S01", "review", clock, TASK)
    assert spec["task_params"] == {"clock": "review"}
    schedule, escalation = spec["actions"]
    assert schedule["action_type"] == "schedule_event"
    assert schedule["params"]["event"] == "workflow.timer.s01_review.task_due"
    assert schedule["params"]["after"] == "48 hours"
    assert schedule["params"]["task_clock"] == "review"
    assert schedule["params"]["when"] == {"fact": "sales_review_needed"}  # starts with the task
    assert escalation["action_type"] == "create_task"
    assert escalation["params"]["role"] == "onboarding.team_lead"
    assert escalation["params"]["when"] == {"event_seen": schedule["params"]["event"]}
    (cancel,) = escalation["params"]["answers"]
    assert cancel["event"] == "command_center.onboarding.cancelled"
    assert cancel["requires_note"] is True


def test_the_answers_of_the_escalation_are_configurable() -> None:
    answers = [
        {"status": "extend", "label": "Give 24 more hours", "event": "a.b"},
        {"status": "cancel", "label": "Cancel", "event": "command_center.onboarding.cancelled"},
    ]
    clock = tc.TaskClock(
        task_position=3,
        after="2 days",
        calendar="business_us",
        escalation=tc.Escalation(role="onboarding.manager", title="Overdue", answers=answers),
    )
    schedule, escalation = tc.expand("S01", "review", clock, TASK)["actions"]
    assert schedule["params"]["calendar"] == "business_us"
    assert escalation["params"]["answers"] == answers
    assert escalation["params"]["role"] == "onboarding.manager"


def test_a_chain_makes_one_deadline_per_level_each_starting_when_the_one_before_fires() -> None:
    clock = tc.TaskClock(
        task_position=3,
        after="48 hours",
        escalation=tc.Escalation(
            clock=tc.Followup(after="24 hours", escalation=tc.Escalation(role="onboarding.manager"))
        ),
    )
    spec = tc.expand("S01", "review", clock, TASK)
    first_sched, first_task, second_sched, second_task = spec["actions"]
    assert first_task["params"]["clock"] == "review_l1"  # the escalation task has its own clock
    assert second_sched["params"]["task_clock"] == "review_l1"
    assert second_sched["params"]["when"] == {"event_seen": first_sched["params"]["event"]}
    assert second_task["params"]["role"] == "onboarding.manager"
    assert "clock" not in second_task["params"]  # the last level has no deadline
    assert tc.events("S01", "review", clock) == [
        (tc.event_type("S01", "review", 0), _AnyText()),
        (tc.event_type("S01", "review", 1), _AnyText()),
    ]


def test_every_expanded_action_passes_the_engines_own_shape_check() -> None:
    clock = tc.TaskClock(
        task_position=3,
        after="48 hours",
        escalation=tc.Escalation(clock=tc.Followup(after="1 day")),
    )
    spec = tc.expand("S01", "review", clock, TASK)
    for action in _actions(spec):
        assert params_problems(action, set()) == [], action.params
    task = Action(
        position=1,
        fires_when="on_event",
        action_type="create_task",
        params={**TASK["params"], **spec["task_params"]},
    )
    assert params_problems(task, set()) == []


def test_a_task_that_starts_with_the_step_gets_a_clock_that_starts_with_the_step() -> None:
    plain = {
        "fires_when": "on_start",
        "params": {"title": "t", "role": "r.s", "user_type": "internal"},
    }
    schedule, _ = tc.expand("S02", "chase", tc.TaskClock(task_position=1, after="1 day"), plain)[
        "actions"
    ]
    assert schedule["fires_when"] == "on_start"
    assert "when" not in schedule["params"]


def test_reading_the_clock_back_gives_what_was_written() -> None:
    clock = tc.TaskClock(
        task_position=3,
        after="48 hours",
        calendar="business_us",
        escalation=tc.Escalation(
            title="Overdue",
            clock=tc.Followup(after="1 day", escalation=tc.Escalation(role="onboarding.manager")),
        ),
    )
    spec = tc.expand("S01", "review", clock, TASK)
    saved = [{"action_type": a["action_type"], "params": a["params"]} for a in spec["actions"]]
    back = tc.read_back(saved, 3)
    assert back["task_position"] == 3 and back["after"] == "48 hours"
    assert back["calendar"] == "business_us"
    assert back["escalation"]["title"] == "Overdue"
    assert back["escalation"]["clock"]["after"] == "1 day"
    assert back["escalation"]["clock"]["escalation"]["role"] == "onboarding.manager"
    assert tc.TaskClock.model_validate(back).model_dump(exclude_none=True)["after"] == "48 hours"


@pytest.mark.parametrize(
    "bad",
    [
        {"task_position": 1, "after": "soon"},
        {"task_position": 0, "after": "1 day"},
        {"task_position": 1, "after": "1 day", "escalation": {"answers": []}},
        {"task_position": 1, "after": "1 day", "escalation": {"surprise": 1}},
        {"task_position": 1, "after": "1 day", "extra": True},
    ],
)
def test_a_bad_definition_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        tc.TaskClock.model_validate(bad)


def test_a_chain_has_a_limit() -> None:
    node: dict[str, Any] = {}
    for _ in range(tc.MAX_LEVELS + 1):
        node = {"clock": {"after": "1 day", "escalation": node}}
    with pytest.raises(ValidationError, match="levels"):
        tc.TaskClock.model_validate({"task_position": 1, "after": "1 day", "escalation": node})


def test_the_task_of_a_step_5_function_escalates_with_the_leads_answers() -> None:
    task = {
        "fires_when": "on_event",
        "params": {"when": {"fact": "credit_open"}, "generation_of": "credit_function"},
    }
    result = tc.expand("S05", "credit_sla", tc.TaskClock(task_position=1, after="2 days"), task)
    answers = result["actions"][1]["params"]["answers"]
    assert [a["status"] for a in answers] == ["terminate", "restart", "return"]
    assert answers[1]["event"] == "command_center.credit.reported"
    assert answers[1]["event_status"] == "restarted" and answers[1]["requires_note"]
