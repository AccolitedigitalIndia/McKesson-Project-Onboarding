"""Review fixes (PR 34): inputs a step waits for, one send per triggering event, final cases,
and a set of done steps that cannot settle."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from tests.controller.test_actions import action, plan, snapshot_with
from tests.controller.test_evaluate import START, decide, saved, snapshot, statuses, task
from tests.mini import mini
from workflow_engine.rules import NoRules
from workflow_engine.snapshot.conditions import negated_step_refs
from workflow_engine.snapshot.parse import SnapshotError, parse_snapshot, validate
from workflow_engine.state.models import OnboardingState
from workflow_engine.steps import StepsDoNotSettle, derive_steps


# ----------------------------------------------------------- a step waits for its inputs
def test_a_step_done_on_its_first_evaluation_still_waits_for_an_on_start_input() -> None:
    """S01 is done at once (its fact holds); its action lacks an input. It is not saved as done:
    the held action would be lost, since a done step is never planned again."""
    needs = task(1, context={"A": {"field": "a"}})
    decision = decide(snapshot(S01=[needs]))
    assert statuses(decision)["S01"] == "needs_attention"
    assert [a.position for a in decision.held] == [1] and decision.actions == ()


def test_the_step_finishes_when_the_input_arrives_and_the_action_goes_out_then() -> None:
    needs = task(1, context={"A": {"field": "a"}})
    snap = snapshot(S01=[needs, task(2, "on_done")])
    waiting = saved(decide(snap), START)
    assert waiting.step_instances["S01"].status == "needs_attention"
    arrived = replace(waiting, values={**waiting.values, "a": "x"})
    decision = decide(snap, arrived)
    assert statuses(decision)["S01"] == "done"
    assert sorted(a.position for a in decision.actions if a.step_code == "S01") == [1, 2]
    assert decision.held == ()


def test_an_on_done_action_without_its_input_keeps_the_step_from_finishing() -> None:
    needs = task(1, "on_done", context={"A": {"field": "a"}})
    snap = snapshot(S01=[needs])
    decision = decide(snap)
    assert statuses(decision)["S01"] == "needs_attention"
    assert not [a for a in decision.actions if a.step_code == "S01"]
    again = saved(decision, START)
    arrived = replace(again, values={**again.values, "a": "x"})
    final = decide(snap, arrived)
    assert statuses(final)["S01"] == "done"
    assert [a.position for a in final.actions if a.step_code == "S01"] == [1]


def test_a_held_on_done_action_is_returned_so_the_caller_can_see_it() -> None:
    needs = task(1, "on_done", context={"A": {"field": "a"}})
    decision = decide(snapshot(S01=[needs]))
    assert [a.position for a in decision.held] == [1] and decision.actions == ()


def test_an_input_that_never_arrives_keeps_the_step_and_the_case_unfinished() -> None:
    """Intended: a step whose action cannot be sent is not done. The case cannot complete (and its
    SLA clock keeps running) until the input arrives or someone overrides it: needs attention."""
    snap = snapshot(S01=[task(1, context={"A": {"field": "a"}})])
    first = decide(snap, START)
    assert statuses(first)["S01"] == "needs_attention"
    state = saved(first, START)
    for _ in range(3):  # however many times it is evaluated after that
        decision = decide(snap, state)
        assert decision.changes == ()  # still waiting, nothing new to save
        assert {r.code: r.saved_status for r in decision.step_results}["S01"] == "needs_attention"
        assert decision.status_change is None  # the case does not complete
        state = saved(decision, state)


# ----------------------------------------------------------- one send per triggering event
def _on_event(inputs: dict[str, Any]) -> dict[str, Any]:
    return action(
        "send_notice",
        1,
        {"when": {"event_seen": "e.start"}, "variables": inputs},
        template="t1",
        audience="customer",
        fires_when="on_event",
    )


def test_an_on_event_action_has_the_same_key_when_an_input_is_corrected() -> None:
    first = plan(snapshot_with(_on_event({"ref": {"case": "opportunity_id"}})), when="on_event")
    corrected_state = OnboardingState(
        values={"email": "a@b.test"},
        attributes={
            "tenant_name": "Patel",
            "opportunity_id": "006-CORRECTED",
            "customer_type": "gpo",
        },
        events_seen=frozenset({"e.start"}),
    )
    second = plan(
        snapshot_with(_on_event({"ref": {"case": "opportunity_id"}})),
        corrected_state,
        when="on_event",
    )
    assert first[0].payload != second[0].payload
    assert first[0].idempotency_key == second[0].idempotency_key


def test_other_actions_still_key_on_what_they_send() -> None:
    one = plan(snapshot_with(action("send_notice", 1, {}, template="t1", audience="a")))
    two = plan(snapshot_with(action("send_notice", 1, {}, template="t2", audience="a")))
    assert one[0].idempotency_key != two[0].idempotency_key


# ----------------------------------------------------------- a case that has ended
@pytest.mark.parametrize("final", ["cancelled", "complete"])
def test_a_cancelled_or_complete_case_gets_no_actions_whatever_state_is_passed(final: str) -> None:
    snap = snapshot(S01=[task(1)])
    decision = decide(snap, replace(START, case_status=final))
    assert decision.actions == () and decision.changes == () and decision.held == ()
    assert decision.status_change is None


# ----------------------------------------------------------- done steps that cannot settle
def _flipping() -> dict[str, Any]:
    raw = mini()
    # S03 is done when S04 is not, and S04 when S03 is not: the done set flips on every pass
    raw["steps"][2]["dependencies"] = []
    raw["steps"][3]["dependencies"] = []
    raw["steps"][2]["done_when"] = {"not": {"step_done": "S04"}}
    raw["steps"][3]["done_when"] = {"not": {"step_done": "S03"}}
    return raw


def test_publishing_refuses_step_done_under_not() -> None:
    problems = validate(_parsed(_flipping()))
    assert any("step_done S04 under not" in p for p in problems)
    assert any("step_done S03 under not" in p for p in problems)


def _parsed(raw: dict[str, Any]) -> Any:
    from workflow_engine.snapshot.models import Snapshot

    return Snapshot.model_validate(raw)


def test_evaluating_a_set_that_does_not_settle_raises_instead_of_guessing() -> None:
    snap = _parsed(_flipping())
    with pytest.raises(StepsDoNotSettle):
        derive_steps(snap, OnboardingState(), NoRules())


def test_parse_snapshot_names_the_problem() -> None:
    with pytest.raises(SnapshotError) as err:
        parse_snapshot(_flipping())
    assert any("under not" in p for p in err.value.problems)


def test_negated_step_refs_counts_the_nots() -> None:
    assert negated_step_refs({"not": {"step_done": "S1"}}) == {"S1"}
    assert negated_step_refs({"not": {"not": {"step_done": "S1"}}}) == set()
    assert negated_step_refs({"all": [{"step_done": "S1"}, {"not": {"step_done": "S2"}}]}) == {"S2"}
