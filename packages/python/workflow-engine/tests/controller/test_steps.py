"""Facts, step state and what a waiting step is waiting for, on the small snapshot."""

from __future__ import annotations

from decimal import Decimal

from tests.mini import mini
from workflow_engine.condition_eval import EvalContext, evaluate_condition
from workflow_engine.expectations import Need, unmet
from workflow_engine.rules import NoRules
from workflow_engine.snapshot.parse import parse_snapshot
from workflow_engine.state.models import DocumentState, OnboardingState, StepInstance
from workflow_engine.steps import StepState, derive_steps

SNAPSHOT = parse_snapshot(mini())


class Yes:
    def satisfied(self, rule_key: str, state: OnboardingState) -> bool:
        return rule_key == "r1"


def ctx(state: OnboardingState, done: frozenset[str] = frozenset()) -> EvalContext:
    return EvalContext(SNAPSHOT, state, NoRules(), steps_done=done)


# ---------------------------------------------------------------- the primitives
def test_the_primitives_read_the_state() -> None:
    state = OnboardingState(
        values={"a": "x", "n": Decimal("3"), "tags": ["t1", "t2"], "empty": None},
        value_statuses={"a": "pending"},
        decisions={"launch": "confirmed"},
        events_seen=frozenset({"e.start"}),
        documents={
            "bank": DocumentState(signed=True, scan_status="clean", validation_status="passed")
        },
    )
    c = ctx(state)

    def yes(expr: dict[str, object]) -> bool:
        return evaluate_condition(expr, c)

    assert yes({"event_seen": "e.start"}) and not yes({"event_seen": "e.other"})
    assert yes({"case_exists": True}) and not evaluate_condition(
        {"case_exists": True}, ctx(OnboardingState(exists=False))
    )
    assert (
        yes({"value_present": "a"})
        and not yes({"value_present": "nope"})
        and not yes({"value_present": "empty"})
    )
    assert yes({"value_equals": {"field": "n", "value": 3}}), "a number equals the same number"
    assert not yes({"value_equals": {"field": "n", "value": 4}}) and not yes(
        {"value_equals": {"field": "nope", "value": 1}}
    )
    assert yes({"value_includes": {"field": "tags", "value": "t2"}}) and not yes(
        {"value_includes": {"field": "a", "value": "x"}}
    )
    assert yes({"value_status": {"any_of": ["pending"]}}) and not yes(
        {"value_status": {"any_of": ["passed"]}}
    )
    assert yes({"document_present": "bank"}) and not yes({"document_present": "tax"})
    assert yes({"document_signed": "bank"}) and not yes({"document_signed": "tax"})
    assert yes(
        {"document_status": {"scan_any_of": ["clean"], "validation_any_of": ["passed", "resolved"]}}
    )
    assert not yes({"document_status": {"scan_any_of": ["infected"]}})
    assert yes({"document_status": {"document": "bank", "scan_any_of": ["clean"]}})
    assert yes({"decision_is": {"kind": "launch", "outcomes": ["confirmed", "x"]}})
    assert not yes({"decision_is": {"kind": "launch", "outcomes": ["denied"]}}) and not yes(
        {"decision_is": {"kind": "other", "outcomes": ["confirmed"]}}
    )
    assert not yes({"step_done": "S01"}) and evaluate_condition(
        {"step_done": "S01"}, ctx(state, frozenset({"S01"}))
    )
    assert not yes({"rule_satisfied": "r1"}), "no rule engine: no rule is satisfied"
    assert not yes({"task_complete": "credit"}), "a task is not tracked yet"


def test_all_any_and_not_combine() -> None:
    c = ctx(OnboardingState(events_seen=frozenset({"e.start"})))
    seen, not_seen = {"event_seen": "e.start"}, {"event_seen": "nope"}
    assert evaluate_condition({"all": [seen, {"not": not_seen}]}, c)
    assert not evaluate_condition({"all": [seen, not_seen]}, c)
    assert evaluate_condition({"any": [not_seen, seen]}, c) and not evaluate_condition(
        {"any": [not_seen]}, c
    )


def test_a_rule_fact_follows_the_rule_evaluator() -> None:
    state = OnboardingState()
    assert not EvalContext(SNAPSHOT, state, NoRules()).fact("rule_ok")
    assert EvalContext(SNAPSHOT, state, Yes()).fact("rule_ok")


# ---------------------------------------------------------------- steps
START = OnboardingState(
    values={"email": "a@b.invalid"},
    events_seen=frozenset({"e.start"}),
)


def test_at_the_start_one_step_is_done_and_the_next_can_run() -> None:
    result = derive_steps(SNAPSHOT, START, NoRules())
    states = {s.code: s.state for s in result.steps}
    assert states == {
        "S01": StepState.DONE,
        "S02": StepState.IN_PROGRESS,
        "S03": StepState.WAITING,
        "S04": StepState.WAITING,
    }
    assert result.facts["started"] and result.facts["exists"] and result.facts["email_known"]
    assert not result.facts["launched"] and not result.facts["rule_ok"]
    assert result.facts["s01_done"], "step_done reads the steps that are done"


def test_a_step_in_progress_says_what_its_done_condition_still_needs() -> None:
    blocker = derive_steps(SNAPSHOT, START, NoRules()).step("S02").blockers[0]
    assert (blocker.label, blocker.kind) == ("Done when", "done_when")
    assert blocker.needs == (Need("value", "a"), Need("value", "b"))


def test_a_waiting_step_says_which_dependency_and_which_fact_and_what_would_help() -> None:
    s03 = derive_steps(SNAPSHOT, START, NoRules()).step("S03")
    assert len(s03.blockers) == 1, "the email dependency is met; only the launch is not"
    blocker = s03.blockers[0]
    assert (blocker.label, blocker.kind) == ("Ready to launch", "dependency")
    assert blocker.unmet_facts == ("ready", "launched")
    assert blocker.needs == (Need("decision", "launch", ("confirmed",)),), (
        "s01_done is true, so it is not listed"
    )


def test_a_decision_moves_the_next_step_on() -> None:
    state = OnboardingState(
        values=START.values, events_seen=START.events_seen, decisions={"launch": "confirmed"}
    )
    result = derive_steps(SNAPSHOT, state, NoRules())
    assert result.step("S03").state is StepState.DONE, "its done condition is that decision"
    assert result.facts["launched"] and result.facts["ready"]


def test_a_rule_that_is_satisfied_lets_its_step_run() -> None:
    result = derive_steps(SNAPSHOT, START, Yes())
    s04 = result.step("S04")
    assert s04.state is StepState.IN_PROGRESS
    assert s04.blockers[0].needs == (Need("task", "credit"),), "a person has to complete the task"
    waiting = derive_steps(SNAPSHOT, START, NoRules()).step("S04")
    assert waiting.blockers[0].needs == (Need("rule", "r1"),)


def test_a_step_done_chain_settles_however_the_steps_are_ordered() -> None:
    raw = mini()
    raw["steps"].reverse()
    result = derive_steps(parse_snapshot(raw), START, NoRules())
    assert {s.code: s.state for s in result.steps}["S01"] is StepState.DONE
    assert result.facts["s01_done"]


def test_a_disabled_step_is_never_done() -> None:
    raw = mini()
    raw["steps"][0]["enabled"] = False
    result = derive_steps(parse_snapshot(raw), START, NoRules())
    assert result.step("S01").state is not StepState.DONE


# ---------------------------------------------------------------- what is unmet
def test_unmet_lists_only_what_could_still_become_true() -> None:
    c = ctx(OnboardingState(events_seen=frozenset({"e.start"})))
    expr = {
        "all": [{"event_seen": "e.start"}, {"value_present": "a"}, {"not": {"value_present": "z"}}]
    }
    found = unmet(expr, c)
    assert found.needs == [Need("value", "a")], "the true branch and the not are left out"
    assert (
        unmet({"event_seen": "e.start"}, c).needs == []
        and unmet({"event_seen": "e.start"}, c).facts == []
    )


def test_unmet_lists_every_alternative_of_an_any_and_the_facts_on_the_way() -> None:
    c = ctx(OnboardingState())
    found = unmet({"any": [{"event_seen": "e.one"}, {"fact": "launched"}]}, c)
    assert found.needs == [Need("event", "e.one"), Need("decision", "launch", ("confirmed",))]
    assert found.facts == ["launched"]


def test_unmet_names_each_kind_of_need() -> None:
    c = ctx(OnboardingState())
    cases: list[tuple[dict[str, object], Need]] = [
        ({"value_equals": {"field": "f", "value": 7}}, Need("value", "f", ("7",))),
        ({"value_includes": {"field": "f", "value": "t"}}, Need("value", "f", ("t",))),
        ({"document_present": "bank"}, Need("document", "bank")),
        ({"document_signed": "bank"}, Need("document", "bank", ("signed",))),
        ({"step_done": "S01"}, Need("step", "S01")),
        ({"value_status": {"any_of": ["passed"]}}, Need("status", "value", ("passed",))),
        (
            {"document_status": {"document": "bank", "scan_any_of": ["clean"]}},
            Need("status", "bank"),
        ),
    ]
    for expr, need in cases:
        assert unmet(expr, c).needs == [need], expr


def test_a_step_whose_done_condition_is_true_but_whose_dependency_is_not_is_waiting() -> None:
    # S03 is done when the launch is confirmed, and depends on s01_done and the email. With the
    # decision but no email, it must not finish: it could not have started.
    state = OnboardingState(events_seen=frozenset({"e.start"}), decisions={"launch": "confirmed"})
    s03 = derive_steps(SNAPSHOT, state, NoRules()).step("S03")
    assert s03.state is StepState.WAITING
    assert [b.label for b in s03.blockers] == ["The email is known"]


def test_identifier_present_reads_the_identifiers_of_the_customer() -> None:
    state = OnboardingState(identifiers={"hin": ("HIN0001",), "other": ()})
    c = ctx(state)
    assert evaluate_condition({"identifier_present": "hin"}, c)
    assert not evaluate_condition({"identifier_present": "other"}, c), "none of that type"
    assert not evaluate_condition({"identifier_present": "nope"}, c)
    assert unmet({"identifier_present": "nope"}, c).needs == [Need("identifier", "nope")]


def test_a_step_that_has_started_is_not_held_back_by_a_dependency_that_turned_false() -> None:
    # S03 depends on the launch AND the email. It started; the launch decision is then taken back
    # (a dependency false again). Having started, it is still in progress, and it finishes on its
    # done condition, not on what it needed to start.
    state = OnboardingState(
        values={"email": "a@b.test"},
        events_seen=frozenset({"e.start"}),
        step_instances={"S03": StepInstance("started")},
    )
    s03 = derive_steps(SNAPSHOT, state, NoRules()).step("S03")
    assert s03.state is StepState.IN_PROGRESS
    assert [b.label for b in s03.blockers] == ["Done when"]
    finished = OnboardingState(
        values={"email": "a@b.test"},
        decisions={"launch": "confirmed"},
        events_seen=frozenset({"e.start"}),
        step_instances={"S03": StepInstance("started")},
    )
    assert derive_steps(SNAPSHOT, finished, NoRules()).step("S03").state is StepState.DONE


def test_a_step_that_has_not_started_still_waits_for_its_dependencies() -> None:
    state = OnboardingState(decisions={"launch": "confirmed"}, events_seen=frozenset({"e.start"}))
    assert derive_steps(SNAPSHOT, state, NoRules()).step("S03").state is StepState.WAITING
