import copy
import io
import json
import re
from pathlib import Path

import pytest
import validate_result as vr
from validate_result import validate_result

FP = "sha256:" + "0" * 64


def doc(**overrides):
    """A valid voided check (lifetime), with no requirement stated."""
    base = {
        "file": "check.pdf",
        "fingerprint": FP,
        "requirement": None,
        "expected_type": None,
        "detected_type": "voided_check",
        "time_model": "lifetime",
        "identification": "fresh",
        "verdict": "valid",
        "checks": [
            {"check": "legible", "passed": True},
            {"check": "required_content", "passed": True},
            {"check": "holder_match", "passed": True},
        ],
        "reasons": [],
        "review_comment": None,
    }
    base.update(overrides)
    return base


def statement(name="wholesaler-nov.pdf", covered=True, **overrides):
    base = doc(
        file=name,
        requirement="wholesaler_statements",
        detected_type="wholesaler_statement",
        time_model="periodic",
        checks=[
            {"check": "type_match", "passed": True},
            {"check": "legible", "passed": True},
            {"check": "holder_match", "passed": True},
            {"check": "period_covered", "passed": covered, "detail": "2026-11-01 to 2026-11-30"},
        ],
    )
    if covered is False:
        base.update(verdict="invalid", reasons=["period_not_covered"])
    base.update(overrides)
    return base


def annual(name, doc_type, **overrides):
    base = doc(
        file=name,
        requirement="financial_statements",
        detected_type=doc_type,
        time_model="annual",
        checks=[
            {"check": "type_match", "passed": True},
            {"check": "holder_match", "passed": True},
            {"check": "years_covered", "passed": True},
        ],
    )
    base.update(overrides)
    return base


def coverage(**overrides):
    base = {
        "applies_to_type": "wholesaler_statement",
        "unit": "months",
        "required": 3,
        "covered_from": "2026-09-01",
        "covered_to": "2026-11-30",
        "gaps": [],
        "passed": True,
    }
    base.update(overrides)
    return base


def years(doc_type, **overrides):
    return coverage(
        applies_to_type=doc_type,
        unit="fiscal_years",
        required=2,
        covered_from="2024-01-01",
        covered_to="2025-12-31",
        **overrides,
    )


def requirement(name="wholesaler_statements", files=("wholesaler-nov.pdf",), **overrides):
    base = {"requirement": name, "stated": True, "met": True, "files": list(files), "detail": None}
    base.update(overrides)
    return base


def result(documents, overall="valid", **extra):
    base = {
        "overall": overall,
        "summary": "1 document uploaded. Approved.",
        "documents": documents,
        "requirements": [],
    }
    base.update(extra)
    return base


def wholesaler_set(covered=True):
    names = ["wholesaler-sep.pdf", "wholesaler-oct.pdf", "wholesaler-nov.pdf"]
    return [statement(name, covered=covered) for name in names], names


def assert_error(errors, fragment):
    assert any(fragment in error for error in errors), errors


# --- well-formed results ----------------------------------------------------------------------


def test_single_valid_document_with_nothing_stated():
    assert validate_result(result([doc()])) == []


def test_three_wholesaler_statements_meet_the_requirement():
    documents, names = wholesaler_set()
    ok = result(documents, coverage=[coverage()], requirements=[requirement(files=names)])
    assert validate_result(ok) == []


def test_several_types_with_a_period_in_one_upload():
    documents, names = wholesaler_set()
    bank = statement(
        "bank-nov.pdf",
        requirement="evidence_of_available_capital",
        detected_type="business_bank_statement",
    )
    ok = result(
        [*documents, bank],
        coverage=[coverage(), coverage(applies_to_type="business_bank_statement", required=1)],
        requirements=[
            requirement(files=names),
            requirement("evidence_of_available_capital", files=["bank-nov.pdf"]),
        ],
    )
    assert validate_result(ok) == []


def test_type_mismatch_against_a_stated_type():
    mismatch = doc(
        expected_type="bank_letter",
        verdict="invalid",
        checks=[{"check": "type_match", "passed": False, "detail": "detected voided_check"}],
        reasons=["type_mismatch"],
    )
    assert validate_result(result([mismatch], overall="invalid")) == []


def test_type_not_accepted_for_the_stated_requirement():
    wrong = doc(
        requirement="wholesaler_statements",
        verdict="invalid",
        checks=[{"check": "type_match", "passed": False}],
        reasons=["type_mismatch"],
    )
    bad = result(
        [wrong],
        overall="invalid",
        requirements=[
            requirement(files=["check.pdf"], met=False, detail="A voided check was uploaded.")
        ],
    )
    assert validate_result(bad) == []


def test_a_look_alike_is_invalid_without_a_detected_type():
    slip = doc(
        requirement="bank_account_verification",
        detected_type=None,
        time_model=None,
        verdict="invalid",
        checks=[{"check": "type_match", "passed": False, "detail": "a deposit slip"}],
        reasons=["type_mismatch"],
    )
    bad = result(
        [slip],
        overall="invalid",
        requirements=[
            requirement(
                "bank_account_verification",
                files=["check.pdf"],
                met=False,
                detail="A deposit slip is not a voided check.",
            )
        ],
    )
    assert validate_result(bad) == []


def test_needs_review_with_an_unknown_type():
    unknown = doc(
        detected_type=None,
        time_model=None,
        verdict="needs_review",
        checks=[{"check": "type_identified", "passed": None}],
        review_comment="The document is not a type in the catalog. Check what it is.",
    )
    assert validate_result(result([unknown], overall="needs_review")) == []


def test_missing_application_fact_gives_needs_review():
    no_context = doc(
        verdict="needs_review",
        checks=[{"check": "legible", "passed": True}, {"check": "holder_match", "passed": None}],
        review_comment="Applicant legal name not provided, so the holder cannot be compared.",
    )
    assert validate_result(result([no_context], overall="needs_review")) == []


# --- top level --------------------------------------------------------------------------------


def test_not_an_object():
    assert validate_result([]) == ["result: must be a JSON object"]


@pytest.mark.parametrize("field", ["overall", "summary", "documents", "requirements"])
def test_required_top_level_fields(field):
    broken = result([doc()])
    del broken[field]
    assert_error(validate_result(broken), field)


def test_documents_cannot_be_empty_or_repeat_a_file():
    assert_error(validate_result(result([])), "documents")
    assert_error(validate_result(result([doc(), doc()])), "more than once")


def test_overall_must_be_an_allowed_value():
    assert_error(validate_result(result([doc()], overall="approved")), "overall")


@pytest.mark.parametrize(
    ("verdicts", "stated_met", "overall"),
    [
        (["valid", "valid"], [], "valid"),
        (["valid", "needs_review"], [], "needs_review"),
        (["needs_review", "invalid"], [], "invalid"),
        (["valid"], [True], "valid"),
        (["valid"], [False], "invalid"),
        (["valid"], [None], "needs_review"),
        (["needs_review"], [False], "invalid"),
    ],
)
def test_overall_rule(verdicts, stated_met, overall):
    assert vr.expected_overall(verdicts, stated_met) == overall


def test_overall_inconsistent_with_the_documents():
    invalid = doc(
        file="b.pdf",
        verdict="invalid",
        checks=[{"check": "holder_match", "passed": False}],
        reasons=["name_mismatch"],
    )
    assert_error(validate_result(result([doc(), invalid], overall="valid")), "give invalid")
    assert_error(validate_result(result([doc()], overall="invalid")), "give valid")


def test_removed_revision_1_fields_are_refused():
    assert_error(validate_result(result([doc(duration_applicable=False)])), "no longer part")
    assert_error(validate_result(result([doc()], duration={"applicable": False})), "replaced")


# --- document fields --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "field",
    [
        "file",
        "fingerprint",
        "requirement",
        "expected_type",
        "detected_type",
        "identification",
        "verdict",
        "checks",
        "reasons",
        "review_comment",
    ],
)
def test_required_document_fields(field):
    broken = doc()
    del broken[field]
    assert_error(validate_result(result([broken])), field)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("verdict", "approved"),
        ("identification", "cached"),
        ("time_model", "periodic"),  # the catalog says a voided check is lifetime
        ("time_model", "forever"),
        ("detected_type", "pan_card"),  # a revision 1 type, no longer in the catalog
        ("expected_type", "passport"),
        ("requirement", "proof_of_identity"),
        ("fingerprint", "md5:abc"),
        ("checks", []),
        ("checks", [{"check": "legible", "passed": "yes"}]),
        ("checks", [{"check": "legible", "passed": True}, {"check": "legible", "passed": True}]),
    ],
)
def test_bad_document_values(field, value):
    assert validate_result(result([doc(**{field: value})])) != []


def test_expected_type_must_be_accepted_for_the_requirement():
    odd = doc(requirement="wholesaler_statements", expected_type="voided_check")
    assert_error(validate_result(result([odd])), "not a type accepted for")


def test_needs_review_requires_a_review_comment():
    needs = doc(verdict="needs_review", checks=[{"check": "legible", "passed": None}])
    assert_error(
        validate_result(result([needs], overall="needs_review")), "review_comment: required"
    )


def test_review_comment_only_on_needs_review():
    assert_error(
        validate_result(result([doc(review_comment="Looks fine.")])), "must be null unless"
    )


def test_valid_needs_every_check_passed_and_no_reasons():
    failed = doc(checks=[{"check": "legible", "passed": False}])
    assert_error(validate_result(result([failed])), "valid needs every check passed")
    assert_error(validate_result(result([doc(reasons=["too_old"])])), "must be empty when valid")


def test_invalid_needs_a_reason_and_a_failed_check():
    no_reason = doc(verdict="invalid", checks=[{"check": "legible", "passed": False}])
    assert_error(validate_result(result([no_reason], overall="invalid")), "reasons: required")
    no_failure = doc(verdict="invalid", reasons=["name_mismatch"])
    assert_error(validate_result(result([no_failure], overall="invalid")), "failed check")


def test_an_undecided_check_cannot_give_a_decision():
    undecided = doc(checks=[{"check": "holder_match", "passed": None}])
    assert_error(validate_result(result([undecided])), "means needs_review")


def test_unknown_type_cannot_be_valid_and_is_invalid_only_as_a_look_alike():
    guess = doc(detected_type=None, time_model=None)
    assert_error(validate_result(result([guess])), "must be needs_review")
    nothing_stated = doc(
        detected_type=None,
        time_model=None,
        verdict="invalid",
        checks=[{"check": "type_match", "passed": False}],
        reasons=["type_mismatch"],
    )
    assert_error(validate_result(result([nothing_stated], overall="invalid")), "needs_review")


def test_mismatch_must_be_invalid_with_type_mismatch():
    wrong = doc(expected_type="bank_letter")
    assert_error(validate_result(result([wrong])), "type_mismatch")
    stray = doc(
        verdict="invalid", checks=[{"check": "legible", "passed": False}], reasons=["type_mismatch"]
    )
    assert_error(validate_result(result([stray], overall="invalid")), "is accepted")


# --- time model -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "check",
    ["not_expired", "recent_enough", "period_covered", "years_covered", "projection_covered"],
)
def test_a_lifetime_document_gets_no_time_check(check):
    lifetime = doc(checks=[{"check": "legible", "passed": True}, {"check": check, "passed": True}])
    assert_error(validate_result(result([lifetime])), f"must not have a {check} check")


@pytest.mark.parametrize(
    ("doc_type", "model", "allowed", "refused"),
    [
        ("bank_letter", "dated", "recent_enough", "period_covered"),
        ("brokerage_statement", "periodic", "recent_enough", "years_covered"),
        ("corporate_tax_return", "annual", "years_covered", "recent_enough"),
        ("financial_projections", "forward", "projection_covered", "period_covered"),
    ],
)
def test_time_checks_by_time_model(doc_type, model, allowed, refused):
    def build(check):
        return doc(
            detected_type=doc_type,
            time_model=model,
            checks=[{"check": "legible", "passed": True}, {"check": check, "passed": True}],
        )

    refused_errors = validate_result(result([build(refused)]))
    assert_error(refused_errors, f"must not have a {refused} check")
    allowed_errors = validate_result(result([build(allowed)]))
    assert not any("must not have" in error for error in allowed_errors)


def test_brokerage_statement_needs_no_coverage_entry():
    brokerage = doc(
        detected_type="brokerage_statement",
        time_model="periodic",
        checks=[{"check": "legible", "passed": True}, {"check": "recent_enough", "passed": True}],
    )
    assert validate_result(result([brokerage])) == []


# --- coverage ---------------------------------------------------------------------------------


def test_a_coverage_check_needs_a_coverage_entry():
    errors = validate_result(result([statement()], requirements=[requirement()]))
    assert_error(errors, "no coverage entry for wholesaler_statement")


def test_coverage_needs_a_document_of_its_type():
    errors = validate_result(result([doc()], coverage=[coverage()]))
    assert_error(errors, "no document of type wholesaler_statement")


def test_coverage_is_only_for_types_with_a_period():
    errors = validate_result(result([doc()], coverage=[coverage(applies_to_type="voided_check")]))
    assert_error(errors, "has no coverage")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("unit", "fiscal_years"),
        ("required", 0),
        ("required", "3"),
        ("required", True),
        ("covered_from", "Sep 2026"),
        ("gaps", [{"from": "2026-10-01"}]),
        ("passed", "yes"),
    ],
)
def test_bad_coverage_values(field, value):
    bad = result([statement()], coverage=[coverage(**{field: value})], requirements=[requirement()])
    assert_error(validate_result(bad), f"coverage[0].{field}")


def test_coverage_cannot_pass_with_gaps_or_appear_twice():
    gaps = coverage(gaps=[{"from": "2026-10-01", "to": "2026-10-31"}])
    assert_error(
        validate_result(result([statement()], coverage=[gaps], requirements=[requirement()])),
        "while gaps are listed",
    )
    twice = result([statement()], coverage=[coverage(), coverage()], requirements=[requirement()])
    assert_error(validate_result(twice), "second coverage entry")


def test_the_coverage_check_must_agree_with_the_coverage():
    bad = result(
        [statement()], coverage=[coverage(passed=False)], requirements=[requirement(met=False)]
    )
    assert_error(validate_result(bad), "disagrees with the coverage")


def test_failed_coverage_makes_the_statements_invalid_and_the_requirement_unmet():
    documents, names = wholesaler_set(covered=False)
    bad = result(
        documents,
        overall="invalid",
        coverage=[coverage(passed=False, gaps=[{"from": "2026-10-01", "to": "2026-10-31"}])],
        requirements=[requirement(files=names, met=False, detail="October 2026 is missing.")],
    )
    assert validate_result(bad) == []


def test_undecided_coverage_is_needs_review():
    off_cycle = statement(
        covered=None,
        verdict="needs_review",
        review_comment="The statement cycle is off the calendar month. Confirm it is the latest.",
    )
    undecided = result(
        [off_cycle],
        overall="needs_review",
        coverage=[coverage(passed=None, required=3)],
        requirements=[requirement(met=None, detail="The statement period could not be decided.")],
    )
    assert validate_result(undecided) == []


# --- requirements -----------------------------------------------------------------------------


def test_a_document_with_a_requirement_needs_a_requirements_entry():
    errors = validate_result(result([statement()], coverage=[coverage()]))
    assert_error(errors, "no entry for wholesaler_statements")


def test_requirement_entry_must_list_its_documents():
    documents, names = wholesaler_set()
    bad = result(documents, coverage=[coverage()], requirements=[requirement(files=names[:2])])
    assert_error(validate_result(bad), "was uploaded for wholesaler_statements")
    stranger = result(
        documents, coverage=[coverage()], requirements=[requirement(files=[*names, "other.pdf"])]
    )
    assert_error(validate_result(stranger), "must list files of this result")


@pytest.mark.parametrize(
    ("field", "value", "fragment"),
    [
        ("stated", "yes", "stated"),
        ("met", "yes", "met"),
        ("requirement", "proof_of_identity", "not a requirement"),
        ("detail", 5, "detail"),
    ],
)
def test_bad_requirement_values(field, value, fragment):
    bad = result([statement()], coverage=[coverage()], requirements=[requirement(**{field: value})])
    assert_error(validate_result(bad), fragment)


def test_unmet_requirement_needs_a_detail():
    documents, names = wholesaler_set(covered=False)
    bad = result(
        documents,
        overall="invalid",
        coverage=[coverage(passed=False)],
        requirements=[requirement(files=names, met=False)],
    )
    assert_error(validate_result(bad), "detail: required when the requirement is not met")


def test_met_needs_a_valid_document_of_an_accepted_alternative():
    invalid = statement(
        verdict="invalid",
        checks=[{"check": "holder_match", "passed": False}],
        reasons=["name_mismatch"],
    )
    bad = result([invalid], overall="invalid", requirements=[requirement()])
    assert_error(validate_result(bad), "do not make up any accepted alternative")


def test_pnl_alone_does_not_meet_financial_statements():
    pnl = annual("pnl.pdf", "financial_statement_pnl")
    claimed = result(
        [pnl],
        coverage=[years("financial_statement_pnl")],
        requirements=[requirement("financial_statements", files=["pnl.pdf"])],
    )
    assert_error(validate_result(claimed), "do not make up any accepted alternative")

    honest = result(
        [pnl],
        overall="invalid",
        coverage=[years("financial_statement_pnl")],
        requirements=[
            requirement(
                "financial_statements",
                files=["pnl.pdf"],
                met=False,
                detail="The balance sheet is missing.",
            )
        ],
    )
    assert validate_result(honest) == []


def test_pnl_and_balance_sheet_together_meet_financial_statements():
    documents = [
        annual("pnl.pdf", "financial_statement_pnl"),
        annual("bs.pdf", "financial_statement_balance_sheet"),
    ]
    ok = result(
        documents,
        coverage=[
            years("financial_statement_pnl"),
            years("financial_statement_balance_sheet"),
        ],
        requirements=[requirement("financial_statements", files=["pnl.pdf", "bs.pdf"])],
    )
    assert validate_result(ok) == []


def test_a_tax_return_meets_financial_statements_in_their_place():
    ok = result(
        [annual("return.pdf", "corporate_tax_return")],
        coverage=[years("corporate_tax_return")],
        requirements=[requirement("financial_statements", files=["return.pdf"])],
    )
    assert validate_result(ok) == []


def test_a_requirement_is_not_met_when_its_coverage_failed_or_is_undecided():
    bad_years = annual(
        "return.pdf",
        "corporate_tax_return",
        verdict="invalid",
        reasons=["period_not_covered"],
        checks=[{"check": "years_covered", "passed": False}],
    )
    failed = result(
        [bad_years],
        overall="invalid",
        coverage=[years("corporate_tax_return", passed=False)],
        requirements=[requirement("financial_statements", files=["return.pdf"])],
    )
    assert_error(validate_result(failed), "do not make up any accepted alternative")


def test_a_stated_requirement_that_is_not_met_makes_the_set_invalid():
    pnl = annual("pnl.pdf", "financial_statement_pnl")
    unmet = requirement(
        "financial_statements", files=["pnl.pdf"], met=False, detail="No balance sheet."
    )
    bad = result(
        [pnl], overall="valid", coverage=[years("financial_statement_pnl")], requirements=[unmet]
    )
    assert_error(validate_result(bad), "give invalid")


def test_an_inferred_requirement_does_not_change_overall():
    pnl = annual(
        "pnl.pdf",
        "financial_statement_pnl",
        checks=[
            {"check": "holder_match", "passed": True},
            {"check": "years_covered", "passed": True},
        ],
    )
    inferred = requirement(
        "financial_statements",
        files=["pnl.pdf"],
        stated=False,
        met=False,
        detail="A balance sheet would also be needed.",
    )
    ok = result([pnl], coverage=[years("financial_statement_pnl")], requirements=[inferred])
    assert validate_result(ok) == []


# --- command line -----------------------------------------------------------------------------


def test_cli_file_ok_and_not_ok(tmp_path, capsys):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(result([doc()])), encoding="utf-8")
    assert vr.main([str(good)]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "errors": []}

    broken = copy.deepcopy(result([doc()]))
    broken["overall"] = "invalid"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(broken), encoding="utf-8")
    assert vr.main([str(bad)]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_cli_stdin_and_bad_json(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(result([doc()]))))
    assert vr.main(["-"]) == 0
    capsys.readouterr()
    monkeypatch.setattr("sys.stdin", io.StringIO("{not json"))
    assert vr.main(["-"]) == 2


# --- the documented examples ------------------------------------------------------------------


def test_every_example_in_output_format_md_is_well_formed():
    text = (Path(__file__).resolve().parent.parent / "references" / "output-format.md").read_text(
        encoding="utf-8"
    )
    examples = [json.loads(block) for block in re.findall(r"```json\n(.*?)```", text, flags=re.S)]
    assert len(examples) >= 5
    for example in examples:
        assert validate_result(example) == [], example["summary"]
    assert {example["overall"] for example in examples} == {"valid", "invalid", "needs_review"}


def test_no_example_holds_a_value_of_the_application_context():
    """Results speak of types and dates, never of who or which account (SKILL.md, Privacy)."""
    skill = Path(__file__).resolve().parent.parent
    text = (skill / "references" / "output-format.md").read_text(encoding="utf-8")
    examples = "\n".join(re.findall(r"```json\n(.*?)```", text, flags=re.S)).lower()
    context = json.loads((skill / "evals" / "cases.json").read_text(encoding="utf-8"))["context"]
    private = [
        context["applicant"]["legal_name"],
        context["applicant"]["dba"],
        *context["related_entities"],
        *context["owners"],
        context["acquisition"]["location"],
        *(account["routing_number"] for account in context["bank_accounts"]),
        *(account["account_last4"] for account in context["bank_accounts"]),
    ]
    for value in private:
        assert value.lower() not in examples, value


def test_valid_periodic_document_must_carry_its_time_check():
    no_check = statement()
    no_check["checks"] = [c for c in no_check["checks"] if c["check"] != "period_covered"]
    bad = result([no_check], coverage=[coverage()], requirements=[requirement()])
    assert_error(validate_result(bad), "needs the period_covered check")


def test_valid_dated_document_must_carry_recent_enough():
    letter = doc(
        file="letter.pdf",
        detected_type="bank_letter",
        time_model="dated",
    )
    assert_error(validate_result(result([letter])), "needs the recent_enough check")


def test_valid_brokerage_needs_recent_enough_not_coverage():
    brokerage = doc(
        file="brokerage.pdf",
        detected_type="brokerage_statement",
        time_model="periodic",
        checks=[
            {"check": "holder_match", "passed": True},
            {"check": "recent_enough", "passed": True},
        ],
    )
    assert validate_result(result([brokerage])) == []


def test_coverage_required_must_match_the_catalog():
    bad = result(
        [statement()],
        coverage=[coverage(required=1)],
        requirements=[requirement()],
    )
    assert_error(validate_result(bad), "the catalog asks 3 months for wholesaler_statement")


def test_met_without_a_coverage_entry_is_refused():
    bad = result([statement()], requirements=[requirement()])
    assert_error(validate_result(bad), "do not make up any accepted alternative")
