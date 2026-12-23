"""The rule engine behind the controller (WORKER_RULES=engine): real rules, no database."""

from __future__ import annotations

from decimal import Decimal

import pytest
from structlog.testing import capture_logs
from workflow_engine.state.models import DocumentState, OnboardingState

from app.config import get_settings
from app.rules import default_rules
from app.rules.engine import EngineRules


@pytest.fixture(scope="module")
def rules() -> EngineRules:
    return EngineRules()


def _state(customer_type: str | None = None, **values: object) -> OnboardingState:
    attributes = {"customer_type": customer_type} if customer_type else {}
    return OnboardingState(attributes=attributes, values=values)


def test_the_mode_builds_the_engine() -> None:
    assert isinstance(default_rules("engine"), EngineRules)


def test_the_seed_rules_are_used_not_a_rule_service(rules: EngineRules) -> None:
    assert "seed files" in rules._rs.source
    assert rules.has_rule("credit_application") and rules.has_rule("required-documents")


def test_a_decided_rule_is_satisfied_and_says_which_statement(rules: EngineRules) -> None:
    state = _state(existing_customer=False, number_of_owners=1)
    assert rules.satisfied("credit_application", state) is True
    result = rules.result_for("credit_application", state)
    assert result is not None
    assert result["outputs"] == {"credit_application": "Short form"}
    assert [s["statement"] for s in result["decided_by"]] == [3]


def test_a_rule_that_lacks_a_fact_is_not_satisfied_not_guessed(rules: EngineRules) -> None:
    state = _state()  # no owners, not known whether an existing customer
    result = rules.result_for("credit_application", state)
    assert result is not None and result["status"] != "decided"
    assert rules.satisfied("credit_application", state) is False


def test_documents_come_back_as_type_keys(rules: EngineRules) -> None:
    state = _state("independent_pharmacy", license_state="Texas")
    assert rules.documents("required_documents", state) == (
        "w_9",
        "bank_statement",
        "state_license_copy",
    )


def test_the_state_license_copy_is_asked_only_once_the_state_is_known(rules: EngineRules) -> None:
    # "for every license state": with no state, only the archetype's documents are asked for
    assert rules.documents("required_documents", _state("gpo")) == ("w_9",)
    assert rules.documents("required_documents", _state("gpo", license_state="Colorado")) == (
        "w_9",
        "state_license_copy",
    )


def test_the_case_fields_become_catalog_facts(rules: EngineRules) -> None:
    facts, dropped = rules.facts_for(
        _state(
            "ltc_facility",
            est_drug_spend=Decimal("250000"),  # the data field is not named as the catalog fact
            number_of_owners=Decimal("2"),
            existing_customer=True,
            not_a_rule_fact="x",
        )
    )
    assert facts["archetype"] == "LTC facility"
    assert facts["annual_spend"] == 250000 and facts["number_of_owners"] == 2
    assert facts["existing_customer"] is True
    assert dropped == [] and "not_a_rule_fact" not in facts


def test_one_unreadable_value_drops_that_fact_only(rules: EngineRules) -> None:
    facts, dropped = rules.facts_for(_state("gpo", license_state="Narnia", number_of_owners=3))
    assert dropped == ["license_state"]
    assert facts["number_of_owners"] == 3 and facts["archetype"] == "GPO"


def test_a_rule_the_engine_lacks_is_answered_by_the_mock(rules: EngineRules) -> None:
    assert rules.answered_by("credit_requirements") == "mock"
    assert rules.satisfied("credit_requirements", _state()) is True
    assert rules.answered_by("credit_application") == "engine"
    assert rules.answered_by("no_such_rule") == "none"
    assert rules.satisfied("no_such_rule", _state()) is False


def test_the_engine_runs_once_per_set_of_facts(rules: EngineRules) -> None:
    calls = 0
    real = rules._engine.evaluate_case

    def counting(*args: object, **kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return real(*args, **kwargs)

    rules._cache.clear()
    rules._engine.evaluate_case = counting
    try:
        state = _state("gpo", number_of_owners=1, existing_customer=False)
        for _ in range(5):
            rules.satisfied("credit_application", state)
            rules.documents("required_documents", state)
        assert calls == 1
        rules.satisfied("credit_application", _state("gpo", number_of_owners=2))
        assert calls == 2
    finally:
        rules._engine.evaluate_case = real


def test_a_fact_value_is_never_logged(rules: EngineRules) -> None:
    rules._cache.clear()
    with capture_logs() as logged:
        rules.satisfied("credit_application", _state(number_of_owners=7919, license_state="Ohio"))
    events = {entry["event"] for entry in logged}
    assert {"rule_evaluated", "rules_evaluated"} <= events
    assert "7919" not in str(logged) and "Ohio" not in str(logged)


def test_the_engine_mode_is_refused_outside_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@localhost/db")
    monkeypatch.setenv(
        "WORKFLOW_RUNNER_TOKENS", '{"bff-internal": "0123456789012345678901234567890"}'
    )
    monkeypatch.setenv("WORKER_RULES", "engine")
    monkeypatch.setenv("ENVIRONMENT", "dev")
    with pytest.raises(RuntimeError, match="ENVIRONMENT=local"):
        get_settings()
    monkeypatch.setenv("ENVIRONMENT", "local")
    assert get_settings().rules_mode == "engine"


def test_intake_requirements_is_judged_against_the_engines_documents(rules: EngineRules) -> None:
    # GPO in Colorado: the engine asks for W-9 and the state license copy (no bank statement)
    state = _state("gpo", license_state="Colorado")
    needed = rules.documents("required_documents", state)
    assert "bank_statement" not in needed and needed
    assert rules.satisfied("intake_requirements", state) is False  # nothing uploaded yet
    passed = DocumentState(scan_status="clean", validation_status="passed")
    done = OnboardingState(
        attributes=state.attributes,
        values=state.values,
        documents={key: passed for key in needed},
    )
    assert rules.satisfied("intake_requirements", done) is True


def test_a_zero_output_is_an_answer_not_no_answer() -> None:
    from app.rules.engine import _is_no_answer

    assert _is_no_answer(0) is False
    assert _is_no_answer(Decimal(0)) is False
    assert all(_is_no_answer(v) for v in (None, False, [], "", {}))
    assert _is_no_answer("Short form") is False


def test_the_cache_keeps_dropped_facts_apart(rules: EngineRules) -> None:
    a = rules.evaluate_all(_state(license_state="Narnia", number_of_owners=1))
    b = rules.evaluate_all(_state(number_of_owners=1))
    assert a["facts_dropped"] == ["license_state"]
    assert b["facts_dropped"] == []
