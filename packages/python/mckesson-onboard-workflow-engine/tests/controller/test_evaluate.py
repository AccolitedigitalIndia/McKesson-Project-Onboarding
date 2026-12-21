"""evaluate: what the controller decides, step by step, on the small snapshot."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from tests.mini import mini
from workflow_engine.controller import evaluate
from workflow_engine.decision.models import Decision
from workflow_engine.rules import NoRules
from workflow_engine.snapshot.models import Snapshot
from workflow_engine.snapshot.parse import parse_snapshot
from workflow_engine.state.models import OnboardingState, StepInstance

NOW = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


def task(position: int, when: str = "on_start", **params: Any) -> dict[str, Any]:
    return {
        "position": position,
        "fires_when": when,
        "action_type": "create_task",
        "queue": None,
        "adapter_operation": None,
        "template": None,
        "audience": None,
        "params": {"role": "onboarding.specialist", "user_type": "internal", **params},
        "param_schema": None,
    }


def snapshot(**actions: list[dict[str, Any]]) -> Snapshot:
    raw = mini()
    raw["data_fields"] += [{"field_key": "a", "data_type": "text", "writer_role": "customer"}]
    for step in raw["steps"]:
        step["actions"] = actions.get(step["code"], [])
    return parse_snapshot(raw)


START = OnboardingState(
    values={"email": "a@b.test"},
    events_seen=frozenset({"e.start"}),
    attributes={"opportunity_id": "006-1"},
)


def decide(snap: Snapshot, state: OnboardingState = START) -> Decision:
    return evaluate(snap, state, NOW, NoRules())


def saved(decision: Decision, state: OnboardingState) -> OnboardingState:
    """The state once the decision has been written."""
    instances = dict(state.step_instances)
    for change in decision.changes:
        instances[change.code] = StepInstance(change.status, change.run_no)
    return replace(state, step_instances=instances)


def statuses(decision: Decision) -> dict[str, str]:
    return {c.code: c.status for c in decision.changes}


def test_at_the_start_a_done_step_is_recorded_and_the_next_that_can_run_is_started() -> None:
    decision = decide(snapshot())
    assert statuses(decision) == {"S01": "done", "S02": "started"}
    assert [c.previous for c in decision.changes] == [None, None]
    assert {r.code: r.state for r in decision.step_results} == {
        "S01": "done",
        "S02": "in_progress",
        "S03": "waiting",
        "S04": "waiting",
    }
    assert {r.code: r.saved_status for r in decision.step_results}["S03"] is None, (
        "a waiting step has no instance"
    )


def test_the_same_state_again_decides_nothing() -> None:
    snap = snapshot(S02=[task(1)])
    first = decide(snap)
    assert not first.is_empty
    again = decide(snap, saved(first, START))
    assert again.is_empty and again.changes == () and again.actions == ()


def test_a_step_that_starts_plans_its_on_start_actions_and_a_done_one_its_on_done() -> None:
    snap = snapshot(S01=[task(1), task(2, "on_done")], S02=[task(1)])
    decision = decide(snap)
    assert [(a.step_code, a.position, a.fires_when) for a in decision.actions] == [
        ("S01", 1, "on_start"),
        ("S01", 2, "on_done"),
        ("S02", 1, "on_start"),
    ]
    assert decision.held == ()


def test_a_step_that_finishes_later_plans_only_its_on_done_actions() -> None:
    snap = snapshot(S02=[task(1), task(2, "on_done")])
    first = decide(snap)
    state = saved(first, START)
    done = replace(state, values={**state.values, "a": "x", "b": "y"})
    decision = decide(snap, done)
    assert statuses(decision) == {"S02": "done"}
    assert decision.changes[0].previous == "started"
    assert [(a.position, a.fires_when) for a in decision.actions] == [(2, "on_done")]


def test_a_dependency_that_becomes_true_starts_the_waiting_step() -> None:
    snap = snapshot(S03=[task(1)])
    state = saved(decide(snap), START)
    ready = replace(state, decisions={"launch": "confirmed"})
    decision = decide(snap, ready)
    assert statuses(decision) == {"S03": "done"}, "its done condition is that decision"
    assert [a.step_code for a in decision.actions] == ["S03"]


def test_a_done_step_is_never_reopened_or_planned_again() -> None:
    snap = snapshot(S01=[task(1)])
    state = saved(decide(snap), START)
    assert state.step_instances["S01"].status == "done"
    assert not [a for a in decide(snap, state).actions if a.step_code == "S01"]
    back = replace(state, events_seen=frozenset())  # even if the facts no longer hold
    assert "S01" not in statuses(decide(snap, back))


def test_an_action_with_an_input_that_has_no_value_flags_the_step_and_is_held() -> None:
    needs = task(1, context={"A": {"field": "a"}})
    snap = snapshot(S02=[needs, task(2)])
    decision = decide(snap)
    assert statuses(decision) == {"S01": "done", "S02": "needs_attention"}
    s02 = next(c for c in decision.changes if c.code == "S02")
    assert s02.waiting_on == ("A",)
    assert [a.position for a in decision.actions] == [2], "the other action goes"
    assert [a.position for a in decision.held] == [1]


def test_once_the_value_arrives_the_step_starts_and_the_held_action_is_planned() -> None:
    needs = task(1, context={"A": {"field": "a"}})
    snap = snapshot(S02=[needs, task(2)])
    flagged = saved(decide(snap), START)
    assert flagged.step_instances["S02"].status == "needs_attention"
    still = decide(snap, flagged)
    assert still.changes == () and [a.position for a in still.held] == [1]
    arrived = replace(flagged, values={**flagged.values, "a": "x"})
    decision = decide(snap, arrived)
    assert statuses(decision) == {"S02": "started"}
    assert decision.changes[0].previous == "needs_attention"
    assert [a.position for a in decision.actions] == [1, 2], (
        "the second has the same key as before, so the writer queues it once"
    )
    assert decision.held == ()


def test_steps_of_the_document_and_value_scopes_and_disabled_steps_are_left_alone() -> None:
    raw = mini()
    raw["steps"][1]["scope"] = "document"
    raw["steps"][0]["enabled"] = False
    decision = decide(parse_snapshot(raw))
    assert decision.changes == ()


def test_a_step_of_the_account_or_form_scope_runs_once_for_the_onboarding() -> None:
    for scope in ("account", "form"):
        raw = mini()
        raw["steps"][1]["scope"] = scope
        raw["steps"][0]["enabled"] = False
        decision = decide(parse_snapshot(raw))
        assert [c.code for c in decision.changes] == ["S02"], scope


def test_a_rule_that_is_satisfied_starts_the_step_that_waits_on_it() -> None:
    class Yes:
        def satisfied(self, rule_key: str, state: OnboardingState) -> bool:
            return True

    snap = snapshot(S04=[task(1)])
    decision = evaluate(snap, START, NOW, Yes())
    assert statuses(decision)["S04"] == "started"


def test_the_decision_carries_the_facts_for_the_log() -> None:
    decision = decide(snapshot())
    assert decision.facts["started"] is True and decision.facts["launched"] is False
    assert decision.evaluated_at == NOW


def on_event(position: int, when: dict[str, Any] | None) -> dict[str, Any]:
    action = task(position, "on_event")
    if when is not None:
        action["params"]["when"] = when
    return action


def test_an_on_event_action_waits_for_its_condition_and_fires_once_it_is_true() -> None:
    snap = snapshot(S02=[on_event(1, {"event_seen": "e.parent.created"})])
    first = decide(snap)
    assert statuses(first) == {"S01": "done", "S02": "started"}
    assert first.actions == (), "the parent entity's event has not been seen"
    state = saved(first, START)
    seen = replace(state, events_seen=state.events_seen | {"e.parent.created"})
    later = decide(snap, seen)
    assert [(a.step_code, a.position, a.fires_when) for a in later.actions] == [
        ("S02", 1, "on_event")
    ]


def test_an_on_event_action_has_the_same_key_each_time_so_it_is_queued_once() -> None:
    snap = snapshot(S02=[on_event(1, {"event_seen": "e.start"})])
    one = decide(snap).actions
    state = saved(decide(snap), START)
    two = decide(snap, state).actions
    assert [a.idempotency_key for a in one] == [a.idempotency_key for a in two]


def test_an_on_event_action_does_not_fire_for_a_step_that_cannot_run_yet() -> None:
    snap = snapshot(S03=[on_event(1, {"event_seen": "e.start"})])
    assert decide(snap).actions == ()


def test_an_on_event_action_must_have_a_condition_and_no_other_action_may() -> None:
    from workflow_engine.snapshot.parse import SnapshotError

    for bad in (
        snapshot_raw(S02=[on_event(1, None)]),
        snapshot_raw(S02=[{**task(1), "params": {"when": {"event_seen": "e.start"}}}]),
        snapshot_raw(S02=[on_event(1, {"fact": "no_such_fact"})]),
    ):
        try:
            parse_snapshot(bad)
        except SnapshotError:
            continue
        raise AssertionError("the snapshot should have been refused")


def snapshot_raw(**actions: list[dict[str, Any]]) -> dict[str, Any]:
    raw = mini()
    raw["data_fields"] += [{"field_key": "a", "data_type": "text", "writer_role": "customer"}]
    for step in raw["steps"]:
        step["actions"] = actions.get(step["code"], [])
    return raw


def test_a_step_saved_as_done_stays_done_when_its_done_condition_turns_false() -> None:
    """The controller never re-opens a done step because its facts changed: only an explicit
    restart does. The v2.2 workflow relies on it (a Credit override finishes S42 at once), so the
    seed must not forget an event that a finished step needed."""
    snap = snapshot()
    # S02 needs the values a and b, which are absent: its done condition is false
    state = replace(START, step_instances={"S02": StepInstance("done", 1)})
    decision = decide(snap, state)
    assert "S02" not in statuses(decision)
    assert {r.code: r.saved_status for r in decision.step_results}["S02"] == "done"
