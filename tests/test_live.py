"""The live-format engine, against the seed rules (no rule service needed)."""

import pytest
from live.engine import (
    RuleSet,
    evaluate,
    evaluate_case,
    explain,
    extract_cases,
    run_examples,
    verify,
)

RS = RuleSet.from_seed()
RULES = RS.runnable_ids()


def with_text(rule_id: str, old: str, new: str) -> RuleSet:
    assert old in RS.texts[rule_id]
    return RuleSet({**RS.texts, rule_id: RS.texts[rule_id].replace(old, new)}, "test")


def test_all_twelve_rules_and_two_lists_are_loaded():
    assert len(RULES) == 12 and sorted(RS.lists()) == [
        "documents-per-archetype",
        "state-address-groups",
    ]


@pytest.mark.parametrize("rule_id", RULES)
def test_every_rule_passes_its_own_examples(rule_id):
    r = run_examples(rule_id, RS)
    assert r["status"] == "ran", r.get("reason")
    assert r["passed"] == r["total"], [x for x in r["results"] if not x["pass"]]


@pytest.mark.parametrize(
    "rule_id,old,new",
    [
        ("monitored-path", "more than $20,000,000", "more than $19,000,000"),
        ("monitored-path", "is more than", "is at least"),
        ("ohio-tddd", "within one year", "within one month"),
        (
            "acceptable-license-types",
            "the license type is APRN, the license is acceptable",
            "the license type is APRN, the license is not acceptable",
        ),
        (
            "controlled-substance-limits",
            "Otherwise, controlled substances allowed is yes",
            "Otherwise, controlled substances allowed is no",
        ),
    ],
)
def test_a_changed_rule_fails_its_examples(rule_id, old, new):
    r = run_examples(rule_id, with_text(rule_id, old, new))
    assert r["passed"] < r["total"]


@pytest.mark.parametrize(
    "bad",
    [
        "If annual spend is roughly $20,000,000, use the monitored path.",
        "If the customer seems risky, use the monitored path.",
        "If annual spend is more than $20,000,000, do whatever is best.",
        "Use the monitored path when spend is high.",
    ],
)
def test_unclear_statements_are_refused_not_guessed(bad):
    rs = with_text(
        "monitored-path", "If annual spend is more than $20,000,000, use the monitored path.", bad
    )
    assert explain("monitored-path", rs)["runnable"] is False
    assert evaluate("monitored-path", {"annual_spend": "$1"}, rs)["status"] == "cannot_run"


def test_first_statement_wins_and_the_decider_is_reported():
    d = evaluate("monitored-path", {"health_system": "Yes", "annual_spend": "$99,000,000"}, RS)
    assert d["outputs"] == {"path": "Monitored"} and [s["statement"] for s in d["decided_by"]] == [
        1
    ]


def test_a_missing_fact_that_could_change_the_answer_is_flagged():
    d = evaluate("monitored-path", {"health_system": "No"}, RS)
    assert d["status"] == "decided_without_all_facts"
    assert d["missing_facts_that_could_change_this"] == ["annual_spend"]
    # ...but not when it cannot matter
    assert evaluate("monitored-path", {"health_system": "Yes"}, RS)["status"] == "decided"


def test_facts_can_be_given_by_label_and_bad_facts_are_rejected():
    assert evaluate("monitored-path", {"Health system": "no", "Annual spend": "20000001"}, RS)[
        "outputs"
    ] == {"path": "Monitored"}
    assert evaluate("monitored-path", {"annual_spend": "lots"}, RS)["status"] == "bad_facts"


def test_a_list_supplies_a_fact_that_was_not_given():
    d = evaluate(
        "license-address-check",
        {"license_state": "Texas", "license_type": "MD", "address_matches_license": "Yes"},
        RS,
    )
    assert d["outputs"] == {"address_check_result": "Match"} and "address_group" in d["looked_up"]


def test_or_belongs_to_the_condition_before_it():
    base = {
        "license_type": "MD",
        "address_matches_physician_license": "No",
        "address_matches_dea": "Yes",
        "approved_attestation": "No",
    }
    assert evaluate("license-address-check", {**base, "address_group": "B"}, RS)["outputs"] == {
        "address_check_result": "Match"
    }
    # a group C case with a DEA match must not be caught by the group B statement
    assert evaluate(
        "license-address-check",
        {
            **base,
            "address_group": "C",
            "license_state": "North Dakota",
            "address_matches_license": "No",
        },
        RS,
    )["outputs"] == {"address_check_result": "Blocked"}


def test_no_statement_applies_is_not_a_decision():
    assert (
        evaluate("acceptable-license-types", {"license_state": "Texas", "license_type": "RN"}, RS)[
            "status"
        ]
        == "no_statement_applied"
    )


def test_a_case_runs_through_every_rule_in_dependency_order():
    c = evaluate_case(
        {"license_state": "Ohio", "license_type": "APRN", "orders_controlled_substances": "Yes"}, RS
    )
    order = c["order"]
    assert order.index("controlled-substance-limits") < order.index("dea-registration")
    assert order.index("license-address-check") < order.index("attestation-request")
    by = {r["rule_id"]: r for r in c["rules"]}
    assert by["controlled-substance-limits"]["outputs"] == {"controlled_substances_allowed": False}
    assert by["dea-registration"]["outputs"] == {"dea_required": False}  # fed by the rule above


def test_an_uncertain_outcome_is_not_passed_on():
    c = evaluate_case({"orders_controlled_substances": "Yes"}, RS)  # no license facts
    by = {r["rule_id"]: r for r in c["rules"]}
    assert by["controlled-substance-limits"]["status"] == "decided_without_all_facts"
    assert by["dea-registration"]["status"] == "decided_without_all_facts"
    assert (
        "controlled_substances_allowed"
        in by["dea-registration"]["missing_facts_that_could_change_this"]
    )


# ---------- CEL ----------


def test_each_condition_is_a_cel_expression():
    st = {s["statement"]: s for s in explain("monitored-path", RS)["statements"]}
    assert st[1]["cel"] == "f.health_system == true"
    assert st[2]["cel"] == "f.annual_spend > 20000000"
    assert st[3]["cel"] is None  # Otherwise has no condition
    st = {s["statement"]: s for s in explain("license-address-check", RS)["statements"]}
    assert (
        st[7]["cel"]
        == '(f.address_group == "B" && (f.address_matches_physician_license == true || f.address_matches_dea == true))'
    )


def test_every_condition_compiles_in_cel():
    import cel

    for rid in RULES:
        for s in RS.compiled(rid).steps:
            if s.cond is not None:
                for mode in ("plain", "sure", "possible"):
                    cel.compile(s.cel(mode))


# ---------- verify: markdown -> cases from the Examples -> engine -> verdict ----------


def test_cases_are_extracted_from_the_examples_table():
    cases = extract_cases("monitored-path", RS)
    assert [c["example"] for c in cases] == [
        "Small clinic",
        "Small health system",
        "Just over the line",
        "Exactly on the line",
    ]
    assert cases[2] == {
        "example": "Just over the line",
        "facts": {"health_system": False, "annual_spend": 20000001},
        "expected": {"path": "Monitored"},
    }


def test_an_empty_cell_leaves_the_fact_unset():
    case = extract_cases("ohio-tddd", RS)[0]
    assert "tddd_exemption_date" not in case["facts"] and case["facts"]["license_state"] == "Texas"


@pytest.mark.parametrize("rule_id", RULES)
def test_every_rule_verifies(rule_id):
    assert verify(rule_id, RS)["verdict"] == "verified"


def test_a_wrong_example_fails_verification_and_names_the_example():
    rs = with_text(
        "monitored-path",
        "| Just over the line  | No            | $20,000,001  | Monitored |",
        "| Just over the line  | No            | $20,000,001  | Automated |",
    )
    v = verify("monitored-path", rs)
    assert v["verdict"] == "failed"
    bad = [e for e in v["examples"] if not e["pass"]]
    assert [e["example"] for e in bad] == ["Just over the line"]
    assert (
        bad[0]["expected"] == {"path": "Automated"}
        and bad[0]["got"] == {"path": "Monitored"}
        and bad[0]["decided_by"] == [2]
    )


def test_a_statement_no_example_reaches_is_reported():
    v = verify("license-address-check", RS)
    assert v["verdict"] == "verified" and v["untested_statements"] == [6, 9]


def test_an_unreadable_rule_or_example_cannot_be_verified():
    assert (
        verify(
            "monitored-path",
            with_text("monitored-path", "use the automated path", "do something sensible"),
        )["verdict"]
        == "cannot_run"
    )
    assert (
        verify(
            "monitored-path", with_text("monitored-path", "| $2,000,000   |", "| a lot        |")
        )["verdict"]
        == "cannot_run"
    )
