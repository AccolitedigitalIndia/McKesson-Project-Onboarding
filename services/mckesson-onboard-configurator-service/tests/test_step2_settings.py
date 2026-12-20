"""The Step 2 settings rules (no database): lengths above zero, reach-out before lock-out and the
link lifetime, the lifetime and sender values, and the check of a draft's snapshot."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError
from workflow_engine import step2_settings as step2

from app.sla_rules import SlaRule

TASK = {"kind": "task", "role": "onboarding.specialist", "user_type": "internal", "title": "x"}


def snapshot(reach_out: str = "48 hours", lock_out: str = "72 hours") -> dict[str, Any]:
    def timer(event: str, after: str) -> dict[str, Any]:
        return {"action_type": "schedule_event", "params": {"event": event, "after": after}}

    return {
        "steps": [
            {
                "code": "S02",
                "actions": [
                    {"action_type": "invite_user", "params": {}},
                    timer(step2.REACH_OUT_EVENT, reach_out),
                    timer(step2.LOCK_OUT_EVENT, lock_out),
                ],
            }
        ]
    }


@pytest.mark.parametrize("after", ["0 hours", "0 minutes", "00:00"])
def test_a_length_of_zero_is_refused(after: str) -> None:
    with pytest.raises(step2.TimerProblem, match="greater than zero"):
        step2.seconds(after, "The time")


@pytest.mark.parametrize("after", ["soon", "", "-5 hours"])
def test_something_that_is_not_a_length_is_refused(after: str) -> None:
    with pytest.raises(step2.TimerProblem):
        step2.seconds(after, "The time")


def test_a_length_above_zero_is_read_in_seconds() -> None:
    assert step2.seconds("48 hours", "The time") == 48 * 3600
    assert step2.seconds("1 day 6 hours", "The time") == 30 * 3600


def test_the_default_link_lifetime_is_the_72_hours_of_the_design_and_fits_the_shipped_timers() -> (
    None
):
    """The link is valid 72 hours and Step 2 locks it out at 72 hours: a default above the
    lock-out would say it is still good after the system locked it out."""
    assert step2.DEFAULT_LINK_LIFETIME_HOURS == 72
    step2.check("48 hours", "72 hours", step2.DEFAULT_LINK_LIFETIME_HOURS)  # reach-out, lock-out
    assert step2.snapshot_problems(snapshot(), step2.DEFAULT_LINK_LIFETIME_HOURS) == []


def test_a_good_set_is_allowed() -> None:
    step2.check("48 hours", "72 hours", 168)


def test_a_reach_out_later_than_the_lock_out_is_refused_with_the_reason() -> None:
    with pytest.raises(step2.TimerProblem, match="earlier than the lock-out"):
        step2.check("80 hours", "72 hours", 168)


def test_a_reach_out_as_late_as_the_lock_out_is_refused() -> None:
    with pytest.raises(step2.TimerProblem, match="earlier than the lock-out"):
        step2.check("72 hours", "72 hours", 168)


def test_a_reach_out_later_than_the_link_lifetime_is_refused() -> None:
    with pytest.raises(step2.TimerProblem, match="link lifetime"):
        step2.check("48 hours", "72 hours", 24)


def test_a_zero_timer_is_refused_before_the_comparison() -> None:
    with pytest.raises(step2.TimerProblem, match="greater than zero"):
        step2.check("0 hours", "72 hours", 168)


@pytest.mark.parametrize(("value", "hours"), [("168", 168), (" 24 ", 24), ("1", 1)])
def test_a_link_lifetime_is_a_whole_number_of_hours(value: str, hours: int) -> None:
    assert step2.link_lifetime_hours(value) == hours


@pytest.mark.parametrize("value", ["0", "-3", "1.5", "a week", "", "9999999"])
def test_a_bad_link_lifetime_is_refused(value: str) -> None:
    with pytest.raises(step2.TimerProblem):
        step2.link_lifetime_hours(value)


def test_the_sender_is_trimmed_and_must_say_something() -> None:
    assert step2.sender("  McKesson Onboarding  ") == "McKesson Onboarding"
    with pytest.raises(step2.TimerProblem, match="empty"):
        step2.sender("   ")
    with pytest.raises(step2.TimerProblem, match="at most"):
        step2.sender("x" * 201)


def test_a_timer_param_set_without_a_length_is_left_alone() -> None:
    step2.check_one_timer({"event": "x"})
    with pytest.raises(step2.TimerProblem, match="greater than zero"):
        step2.check_one_timer({"event": "x", "after": "0 hours"})


def test_the_snapshot_of_a_good_draft_has_no_problem() -> None:
    assert step2.snapshot_problems(snapshot(), 168) == []


def test_the_snapshot_of_a_bad_draft_says_what_is_wrong() -> None:
    found = step2.snapshot_problems(snapshot("90 hours", "72 hours"), 168)
    assert len(found) == 1 and "earlier than the lock-out" in found[0]
    assert "greater than zero" in step2.snapshot_problems(snapshot("0 hours"), 168)[0]


def test_a_workflow_with_no_step_2_timers_is_not_judged() -> None:
    assert step2.snapshot_problems({"steps": [{"code": "S03", "actions": []}]}, 168) == []


def test_an_sla_rule_with_a_zero_length_is_refused() -> None:
    with pytest.raises(ValidationError, match="greater than zero"):
        SlaRule.model_validate({"reminder": {"after": "0 hours", "respond": TASK}})
