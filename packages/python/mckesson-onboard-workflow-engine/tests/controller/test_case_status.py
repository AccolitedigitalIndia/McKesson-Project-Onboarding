"""plan_status: hold, resume, cancel and close move the status, and nothing else does."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.controller.test_evaluate import START, decide, snapshot
from workflow_engine.case_status import ALLOWED, KIND, plan_status
from workflow_engine.decision.models import StatusChange
from workflow_engine.state.models import OnboardingState, StepInstance


def asked(status: str, to: str | None) -> OnboardingState:
    decisions = {} if to is None else {KIND: to}
    return replace(START, case_status=status, decisions=decisions)


@pytest.mark.parametrize(("now", "wanted"), sorted(ALLOWED))
def test_an_allowed_move_is_applied(now: str, wanted: str) -> None:
    assert plan_status(asked(now, wanted)) == (StatusChange(now, wanted), None)


def test_no_request_or_the_status_already_asked_for_changes_nothing() -> None:
    assert plan_status(asked("active", None)) == (None, None)
    assert plan_status(asked("on_hold", "on_hold")) == (None, None)
    assert plan_status(asked("active", "active")) == (None, None)


@pytest.mark.parametrize(
    ("now", "wanted"),
    [
        ("complete", "cancelled"),
        ("complete", "on_hold"),
        ("cancelled", "active"),
        ("cancelled", "on_hold"),
        ("cancelled", "complete"),
        ("active", "postponed"),
        ("postponed", "active"),
    ],
)
def test_any_other_move_is_ignored_and_says_why(now: str, wanted: str) -> None:
    change, ignored = plan_status(asked(now, wanted))
    assert change is None
    assert ignored == f"{now} to {wanted} is not an allowed move"


def test_the_controller_puts_the_change_in_the_decision() -> None:
    snap = snapshot()
    held = decide(snap, asked("active", "on_hold"))
    assert held.status_change == StatusChange("active", "on_hold")
    assert not held.is_empty
    assert decide(snap, asked("on_hold", "on_hold")).status_change is None


def test_once_written_the_same_state_decides_no_status_change() -> None:
    snap = snapshot()
    first = decide(snap, asked("active", "cancelled"))
    assert first.status_change == StatusChange("active", "cancelled")
    again = decide(snap, asked("cancelled", "cancelled"))
    assert again.status_change is None and again.status_ignored is None


def test_an_ignored_request_is_reported_by_the_controller() -> None:
    decision = decide(snapshot(), asked("complete", "cancelled"))
    assert decision.status_change is None
    assert decision.status_ignored == "complete to cancelled is not an allowed move"


def test_a_hold_or_cancel_decides_nothing_else() -> None:
    """The status moves and no step starts and no action is queued in the same decision."""
    snap = snapshot()
    plain = decide(snap)
    assert plain.changes, "the same state would otherwise start steps"
    for wanted in ("on_hold", "cancelled"):
        decision = decide(snap, asked("active", wanted))
        assert decision.status_change == StatusChange("active", wanted)
        assert not decision.changes and not decision.actions and not decision.clock_changes


def test_a_resume_is_decided_with_the_rest() -> None:
    """Going back to active does not hold the evaluation back: the worker applies it first."""
    decision = decide(snapshot(), asked("on_hold", "active"))
    assert decision.status_change == StatusChange("on_hold", "active")


def test_the_onboarding_is_complete_only_when_every_enabled_step_is_done() -> None:
    snap = snapshot()
    done = {s.code: StepInstance("done", 1) for s in snap.steps if s.enabled}
    every = decide(snap, replace(START, step_instances=done))
    assert every.status_change == StatusChange("active", "complete")
    one_short = dict(done)
    del one_short[snap.steps[-1].code]
    assert decide(snap, replace(START, step_instances=one_short)).status_change is None


def test_a_complete_onboarding_stays_complete() -> None:
    decision = decide(snapshot(), replace(START, case_status="complete"))
    assert decision.status_change is None


def test_a_close_records_the_steps_it_finishes_and_plans_nothing_new() -> None:
    """Flow v2.4: the GPO specialist's close asks for ``complete`` while the case is active. The
    steps that are done by then (S06 in the workflow) are written as done, but nothing is sent."""
    snap = snapshot()
    plain = decide(snap)
    assert plain.changes, "the same state starts steps"
    decision = decide(snap, asked("active", "complete"))
    assert decision.status_change == StatusChange("active", "complete")
    assert decision.changes == plain.changes
    assert not decision.actions and not decision.held
