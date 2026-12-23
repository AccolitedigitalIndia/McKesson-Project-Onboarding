"""The Workflow Runner's "Rule engine" card: the trace of one onboarding, from a stub repository."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from mckesson_db.access import tenant_scope
from workflow_engine.rules import NoRules
from workflow_engine.state.models import OnboardingState

from app.console.service import rule_trace
from app.rules.engine import EngineRules
from app.rules.mock import MockRules

SCOPE = tenant_scope([])
CASE = uuid.uuid4()
SNAPSHOT: dict[str, Any] = {
    "workflow_key": "demo",
    "version_no": 1,
    "rule_versions": [
        {"rule": "credit_application", "version": 1, "kind": "decision", "expression": {}},
        {"rule": "credit_requirements", "version": 1, "kind": "decision", "expression": {}},
    ],
    "sla_targets": [],
    "facts": [
        {
            "fact_key": "credit_decided",
            "label": "Credit application decided",
            "scope": "onboarding",
            "rule": "credit_application",
            "expression": {"rule_satisfied": "credit_application"},
        },
        {
            "fact_key": "credit_ready",
            "label": "Credit requirements met",
            "scope": "onboarding",
            "rule": "credit_requirements",
            "expression": {"rule_satisfied": "credit_requirements"},
        },
    ],
    "steps": [],
    "parameters": {},
    "data_fields": [],
    "document_types": [],
    "calendars": [],
}


class _Repo:
    def __init__(self, state: OnboardingState) -> None:
        self._state = state

    async def workflow(self, case_uid: uuid.UUID, scope: object = None) -> object:
        return object()

    async def snapshot_json(self, case_uid: uuid.UUID) -> dict[str, Any]:
        return SNAPSHOT

    async def state(self, case_uid: uuid.UUID) -> object:
        return SimpleNamespace(state=self._state)


@pytest.fixture(scope="module")
def rules() -> EngineRules:
    return EngineRules()


async def test_the_trace_shows_each_rule_and_who_answers_the_workflows_rules(
    rules: EngineRules,
) -> None:
    state = OnboardingState(
        attributes={"customer_type": "gpo"},
        values={"existing_customer": False, "number_of_owners": 1},
    )
    trace = await rule_trace(_Repo(state), CASE, rules, SCOPE)  # type: ignore[arg-type]
    assert trace.mode == "engine" and trace.pinned_rules == 2
    assert trace.facts["archetype"] == "GPO"
    credit = next(r for r in trace.rules if r.rule_id == "credit-application")
    assert credit.status == "decided" and credit.outputs == {"credit_application": "Short form"}
    assert [s.statement for s in credit.decided_by] == [3]
    assert {(w.rule_key, w.answered_by, w.satisfied) for w in trace.workflow_rules} == {
        ("credit_application", "engine", True),
        ("credit_requirements", "mock", True),
    }


async def test_a_rule_missing_facts_is_shown_as_not_satisfied(rules: EngineRules) -> None:
    trace = await rule_trace(_Repo(OnboardingState()), CASE, rules, SCOPE)  # type: ignore[arg-type]
    credit = next(r for r in trace.rules if r.rule_id == "credit-application")
    assert credit.status != "decided" and "number_of_owners" in credit.facts_not_given
    assert ("credit_application", "engine", False) in {
        (w.rule_key, w.answered_by, w.satisfied) for w in trace.workflow_rules
    }


@pytest.mark.parametrize(
    ("evaluator", "mode"), [(None, "off"), (NoRules(), "off"), (MockRules(), "mock")]
)
async def test_without_the_engine_the_trace_only_says_so(evaluator: object, mode: str) -> None:
    trace = await rule_trace(_Repo(OnboardingState()), CASE, evaluator, SCOPE)  # type: ignore[arg-type]
    assert trace.mode == mode and trace.rules == [] and trace.workflow_rules == []


async def test_the_simulator_says_which_statement_asked_for_each_document(
    rules: EngineRules,
) -> None:
    from app.console.schemas import RuleSimulationIn
    from app.console.service import simulate_rules

    case = OnboardingState(attributes={"customer_type": "gpo"}, values={"number_of_owners": 1})
    body = RuleSimulationIn(customer_type="independent_pharmacy", values={"license_state": "Texas"})
    sim = await simulate_rules(_Repo(case), CASE, rules, body, SCOPE)  # type: ignore[arg-type]
    asked = {d.type_key: (d.statement, d.why) for d in sim.documents}
    assert list(asked) == ["w_9", "bank_statement", "state_license_copy"]
    assert asked["w_9"][0] == 1 and "archetype" in asked["w_9"][1]
    assert asked["state_license_copy"][0] == 2 and "license state" in asked["state_license_copy"][1]
    assert sim.facts["archetype"] == "Independent pharmacy" and sim.facts["number_of_owners"] == 1


async def test_a_blank_value_clears_the_fact_and_the_case_is_unchanged(
    rules: EngineRules,
) -> None:
    from app.console.schemas import RuleSimulationIn
    from app.console.service import simulate_rules

    case = OnboardingState(
        attributes={"customer_type": "gpo"}, values={"license_state": "Ohio", "number_of_owners": 2}
    )
    sim = await simulate_rules(
        _Repo(case),
        CASE,
        rules,
        RuleSimulationIn(values={"license_state": ""}),  # type: ignore[arg-type]
        SCOPE,
    )
    assert [d.type_key for d in sim.documents] == ["w_9"]  # no state: no state license copy
    assert case.values["license_state"] == "Ohio"


async def test_the_simulator_needs_the_engine() -> None:
    from app.console.schemas import RuleSimulationIn
    from app.console.service import simulate_rules
    from app.errors import ApiError

    with pytest.raises(ApiError):
        await simulate_rules(_Repo(OnboardingState()), CASE, MockRules(), RuleSimulationIn(), SCOPE)  # type: ignore[arg-type]
