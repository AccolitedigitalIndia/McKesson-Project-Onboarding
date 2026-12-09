"""The live rules: the 9 rule facts of the Model design tab, answered by the pinned rule versions.

The rule text is read from the seed (int-test/db/025_reqfacts_rule_versions.sql) exactly as it is pinned:
version 2 of the 9 stage-catalog rules, and the POC rule required_documents with its list.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

import pytest
from wf_engine.rules import NoRules
from wf_engine.snapshot.models import DataFieldDef, RuleVersion, Snapshot
from wf_engine.state.models import DocumentState, OnboardingState

from app.rules import RuleProvider, bind, default_rules
from app.rules.facts import label_key, rule_inputs
from app.rules.live import LIVE_RULES, REQUIREMENT_RULES, BoundLiveRules, LiveRules, rule_text
from app.rules.mock import DOCUMENTS_BY_CUSTOMER_TYPE, MockRules
from tests.sql_files import SCRIPTS_DIR

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
STAGE_RULES = sorted(LIVE_RULES - {"required_documents"})
FIELDS = ("dea_number", "license_state", "license_type", "legal_name", "address", "services")
DOCUMENT_TYPES = (
    "w_9",
    "bank_statement",
    "credit_application",
    "state_license_copy",
    "declaration_form",
    "tddd_license",
)
VERIFIED = DocumentState(scan_status="clean", validation_status="passed", version_no=1)
SIGNED = DocumentState(signed=True, scan_status="clean", validation_status="passed", version_no=1)


def _markups() -> dict[tuple[str, int], str]:
    """Every rule markup of the seed, by (rule key, version). A later insert is a later version."""
    sql = (SCRIPTS_DIR / "025_reqfacts_rule_versions.sql").read_text(encoding="utf-8")
    found: dict[tuple[str, int], str] = {}
    for m in re.finditer(r"\('([a-z0-9_]+)',\s*'(---\n.*?)'\)", sql, re.S):
        text = m.group(2).replace("''", "'")
        version = int(re.search(r"^version: (\d+)$", text, re.M).group(1))  # type: ignore[union-attr]
        found[(m.group(1), version)] = text
    return found


MARKUPS = _markups()


def _pin(key: str, version: int) -> RuleVersion:
    return RuleVersion(
        rule=key,
        version=version,
        kind="decision",
        expression={"markdown": MARKUPS[(key, version)], "state": "approved", "author": "seed"},
    )


def _snapshot(version: int = 2, *, without: str | None = None) -> Snapshot:
    pins = [_pin(key, version) for key in STAGE_RULES if key != without]
    pins += [_pin("required_documents", 1), _pin("documents_per_archetype", 1)]
    return Snapshot(
        workflow_key="provider_solutions",
        version_no=1,
        rule_versions=pins,
        sla_targets=[],
        facts=[],
        steps=[],
        parameters={},
        data_fields=[
            DataFieldDef(field_key=f, data_type="text", writer_role="customer") for f in FIELDS
        ],
        document_types=list(DOCUMENT_TYPES),
        calendars=[],
    )


PROVIDER = LiveRules()


def _rules(snapshot: Snapshot | None = None) -> BoundLiveRules:
    return PROVIDER.bind(snapshot or _snapshot(), NOW)


def _state(
    customer_type: str = "gpo",
    *,
    statuses: dict[str, str] | None = None,
    docs: dict[str, DocumentState] | None = None,
) -> OnboardingState:
    statuses = statuses if statuses is not None else dict.fromkeys(FIELDS[:3], "passed")
    values: dict[str, Any] = {
        "dea_number": "AB1234563",
        "license_state": "OH",
        "license_type": "Pharmacy",
    }
    return OnboardingState(
        attributes={"customer_type": customer_type},
        values={k: v for k, v in values.items() if k in statuses},
        value_statuses=statuses,
        documents=docs or {},
    )


# ------------------------------------------------------------------ the seeded rules


def test_the_seed_has_version_2_of_the_9_rules() -> None:
    assert {k for k, v in MARKUPS if v == 2} == set(STAGE_RULES)
    assert all((k, 1) in MARKUPS for k in STAGE_RULES)


@pytest.mark.parametrize("key", STAGE_RULES)
def test_every_rule_gives_what_its_examples_expect(key: str) -> None:
    rs = PROVIDER.rule_set(_snapshot())
    result = PROVIDER._engine.verify(key, rs)
    assert result["verdict"] == "verified", result.get("summary") or result.get("reason")


# ------------------------------------------------------------------ decision rules


def test_the_gpo_requires_enrollment_for_every_customer_type() -> None:
    for customer_type in ("gpo", "independent_pharmacy", "other"):
        assert _rules().satisfied("gpo_enrollment_needed", _state(customer_type)) is True


def test_the_declarations_are_determined() -> None:
    assert _rules().satisfied("declarations_required", _state()) is True


# ------------------------------------------------------------------ requirement rules


@pytest.mark.parametrize(
    "key",
    [
        "gpo_form_requirements",
        "declaration_form_requirements",
        "customer_center_requirements",
        "tech_setup_requirements",
    ],
)
def test_a_rule_that_requires_no_value_is_satisfied(key: str) -> None:
    assert _rules().satisfied(key, _state(statuses={})) is True


def test_account_values_are_validated_only_when_each_required_value_passed_or_was_resolved() -> (
    None
):
    rules = _rules()
    assert rules.satisfied("sap_account_requirements", _state()) is True
    resolved = _state(
        statuses={"dea_number": "resolved", "license_state": "passed", "license_type": "passed"}
    )
    assert rules.satisfied("sap_account_requirements", resolved) is True
    pending = _state(
        statuses={"dea_number": "pending", "license_state": "passed", "license_type": "passed"}
    )
    assert rules.satisfied("sap_account_requirements", pending) is False
    failed = _state(
        statuses={"dea_number": "discrepancy", "license_state": "passed", "license_type": "passed"}
    )
    assert rules.satisfied("sap_account_requirements", failed) is False
    missing = _state(statuses={"license_state": "passed", "license_type": "passed"})
    assert rules.satisfied("sap_account_requirements", missing) is False


def test_credit_requires_the_documents_of_the_customer_type() -> None:
    rules = _rules()
    assert rules.satisfied("credit_requirements", _state("gpo")) is False
    assert rules.satisfied("credit_requirements", _state("gpo", docs={"w_9": VERIFIED})) is True
    pharmacy = _state("independent_pharmacy", docs={"w_9": VERIFIED})
    assert rules.satisfied("credit_requirements", pharmacy) is False
    pharmacy = _state("independent_pharmacy", docs={"w_9": VERIFIED, "bank_statement": VERIFIED})
    assert rules.satisfied("credit_requirements", pharmacy) is True
    checking = DocumentState(scan_status="clean", validation_status="pending", version_no=1)
    assert rules.satisfied("credit_requirements", _state("gpo", docs={"w_9": checking})) is False


def test_intake_needs_the_values_the_documents_and_the_signed_credit_application() -> None:
    rules = _rules()
    docs = {"w_9": VERIFIED, "state_license_copy": VERIFIED}
    assert rules.satisfied("intake_requirements", _state(docs=docs)) is False  # not signed
    docs["credit_application"] = SIGNED
    assert rules.satisfied("intake_requirements", _state(docs=docs)) is True
    missing = {k: v for k, v in docs.items() if k != "state_license_copy"}
    assert rules.satisfied("intake_requirements", _state(docs=missing)) is False
    unchecked = _state(docs=docs, statuses={"dea_number": "passed", "license_state": "passed"})
    assert rules.satisfied("intake_requirements", unchecked) is False


def test_intake_goes_back_to_false_when_a_requirement_is_no_longer_met() -> None:
    rules = _rules()
    docs = {"w_9": VERIFIED, "state_license_copy": VERIFIED, "credit_application": SIGNED}
    assert rules.satisfied("intake_requirements", _state(docs=docs)) is True
    docs["w_9"] = DocumentState(scan_status="clean", validation_status="pending", version_no=2)
    assert rules.satisfied("intake_requirements", _state(docs=docs)) is False


# ------------------------------------------------------------------ required_documents


@pytest.mark.parametrize("customer_type", sorted(DOCUMENTS_BY_CUSTOMER_TYPE))
def test_required_documents_gives_what_the_pinned_list_gives(customer_type: str) -> None:
    got = _rules().documents("required_documents", _state(customer_type))
    if customer_type == "healthcare_network":
        # the pinned list asks a healthcare network for a credit application, not a bank
        # statement; the mock's table differs from the list here
        assert got == ("credit_application", "state_license_copy", "w_9")
    else:
        assert got == tuple(sorted(MockRules.required_documents(customer_type)))


def test_without_a_license_state_no_state_license_copy_is_asked_for() -> None:
    # "For every license state" applies to none: the rule decides on the archetype alone. Intake
    # still waits, because the license state is one of its required values.
    state = _state(statuses={"dea_number": "passed"})
    rules = _rules()
    assert rules.documents("required_documents", state) == ("w_9",)
    assert rules.satisfied("required_documents", state) is True
    assert rules.satisfied("intake_requirements", state) is False


# ------------------------------------------------------------------ fail closed


def test_a_skeleton_rule_is_not_satisfied() -> None:
    rules = _rules(_snapshot(version=1))
    for key in STAGE_RULES:
        assert rules.satisfied(key, _state()) is False, key


def test_a_rule_the_snapshot_does_not_pin_is_not_satisfied() -> None:
    rules = _rules(_snapshot(without="gpo_enrollment_needed"))
    assert rules.satisfied("gpo_enrollment_needed", _state()) is False


def test_a_rule_outside_the_tab_is_not_run() -> None:
    assert _rules().satisfied("credit_application", _state()) is False
    assert _rules().documents("credit_requirements", _state()) == ()


def test_a_required_value_the_snapshot_has_no_field_for_is_not_met() -> None:
    snapshot = _snapshot().model_copy(
        update={
            "data_fields": [
                DataFieldDef(field_key="license_state", data_type="text", writer_role="customer")
            ]
        }
    )
    assert _rules(snapshot).satisfied("sap_account_requirements", _state()) is False


def test_unbound_live_rules_answer_nothing() -> None:
    assert LiveRules().satisfied("gpo_enrollment_needed", _state()) is False
    assert LiveRules().documents("required_documents", _state()) == ()


# ------------------------------------------------------------------ binding and caching


def test_the_modes_and_binding() -> None:
    live = default_rules("live")
    assert isinstance(live, RuleProvider)
    assert isinstance(bind(live, _snapshot(), NOW), BoundLiveRules)
    mock = default_rules("mock")
    assert bind(mock, _snapshot(), NOW) is mock
    assert isinstance(bind(None, _snapshot(), NOW), NoRules)


def test_a_rule_runs_once_per_state(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    real = PROVIDER._engine.evaluate

    def counting(rule_id: str, facts: dict[str, Any], rs: Any) -> Any:
        calls.append(rule_id)
        return real(rule_id, facts, rs)

    monkeypatch.setattr(PROVIDER._engine, "evaluate", counting)
    rules, state = _rules(), _state()
    for _ in range(5):
        rules.satisfied("sap_account_requirements", state)
    assert calls == ["sap_account_requirements"]
    rules.satisfied("sap_account_requirements", _state())  # a new state is worked out again
    assert calls == ["sap_account_requirements"] * 2


def test_the_compiled_rules_are_kept_per_set_of_pins() -> None:
    assert PROVIDER.rule_set(_snapshot()) is PROVIDER.rule_set(_snapshot())
    assert PROVIDER.rule_set(_snapshot()) is not PROVIDER.rule_set(_snapshot(version=1))


# ------------------------------------------------------------------ the fact mapping


def test_the_inputs_come_from_the_state_in_catalog_terms() -> None:
    state = _state("ltc_facility")
    got = rule_inputs(
        ["archetype", "license_state", "evaluation_date", "number_of_owners"], state, NOW
    )
    assert got == {
        "archetype": "LTC facility",
        "license_state": "Ohio",
        "evaluation_date": NOW.date(),
    }


def test_a_label_is_read_as_a_key() -> None:
    assert [
        label_key(x) for x in ("W-9", "State license copy", "DEA number", "Ship-to confirmed")
    ] == [
        "w_9",
        "state_license_copy",
        "dea_number",
        "ship_to_confirmed",
    ]


def test_every_requirement_rule_is_live() -> None:
    assert REQUIREMENT_RULES <= LIVE_RULES and len(LIVE_RULES) == 10


def test_the_markup_is_read_from_the_one_shape_of_the_expression() -> None:
    text = MARKUPS[("sap_account_requirements", 2)]
    assert (
        rule_text({"markdown": text, "state": "approved", "effective_date": "2026-12-08"}) == text
    )
    assert rule_text({"format": "markdown", "text": text}) is None  # the old seed shape is gone
    assert rule_text({"markdown": ""}) is None


def test_the_seed_names_rules_and_lists_as_the_rule_editor_does() -> None:
    # ids with hyphens in the markup, as the rule editor requires; the keys keep underscores
    assert "id: sap-account-requirements" in MARKUPS[("sap_account_requirements", 2)]
    assert "lists: [documents-per-archetype]" in MARKUPS[("required_documents", 1)]


def test_a_list_is_found_by_either_spelling_of_its_id() -> None:
    snapshot = _snapshot()
    underscored = MARKUPS[("required_documents", 1)].replace(
        "lists: [documents-per-archetype]", "lists: [documents_per_archetype]"
    )
    pins = [
        p.model_copy(update={"expression": {"markdown": underscored}})
        if p.rule == "required_documents"
        else p
        for p in snapshot.rule_versions
    ]
    for pinned in (snapshot, snapshot.model_copy(update={"rule_versions": pins})):
        assert LiveRules().bind(pinned, NOW).documents("required_documents", _state()) == (
            "state_license_copy",
            "w_9",
        )
