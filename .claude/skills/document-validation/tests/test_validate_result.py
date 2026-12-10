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
    """A valid lifetime document; override fields to build the case under test."""
    base = {
        "file": "pan.pdf",
        "fingerprint": FP,
        "expected_type": None,
        "detected_type": "pan_card",
        "time_model": "lifetime",
        "duration_applicable": False,
        "identification": "fresh",
        "verdict": "valid",
        "checks": [
            {"check": "legible", "passed": True},
            {"check": "required_fields", "passed": True},
        ],
        "reasons": [],
        "review_comment": None,
    }
    base.update(overrides)
    return base


def statement(name="statement-sep.pdf", covered=True, **overrides):
    base = doc(
        file=name,
        expected_type="bank_statement",
        detected_type="bank_statement",
        time_model="periodic",
        duration_applicable=True,
        checks=[
            {"check": "type_match", "passed": True},
            {"check": "legible", "passed": True},
            {"check": "recent_enough", "passed": True},
            {"check": "period_covered", "passed": covered, "detail": "2026-09-01 to 2026-09-30"},
        ],
    )
    if not covered:
        base.update(verdict="invalid", reasons=["period_not_covered"])
    base.update(overrides)
    return base


def duration(**overrides):
    base = {
        "applies_to_type": "bank_statement",
        "required_months": 3,
        "covered_from": "2026-09-01",
        "covered_to": "2026-11-30",
        "gaps": [],
        "passed": True,
    }
    base.update(overrides)
    return base


def result(documents, overall="valid", **extra):
    return {
        "overall": overall,
        "summary": "1 document uploaded. Approved.",
        "documents": documents,
        **extra,
    }


def assert_error(errors, fragment):
    assert any(fragment in error for error in errors), errors


# --- well-formed results ----------------------------------------------------------------------


def test_single_valid_document():
    assert validate_result(result([doc()])) == []


def test_s3_three_statements_with_duration():
    documents = [statement("sep.pdf"), statement("oct.pdf"), statement("nov.pdf")]
    assert validate_result(result(documents, duration=duration())) == []


def test_mixed_upload_applies_the_duration_to_the_periodic_documents_only():
    documents = [doc(), statement("sep.pdf"), statement("oct.pdf"), statement("nov.pdf")]
    assert validate_result(result(documents, duration=duration())) == []


def test_duration_with_only_lifetime_and_expiring_documents_is_not_applicable_and_fails_nothing():
    licence = doc(
        file="dea.pdf",
        detected_type="dea_registration",
        time_model="expiring",
        checks=[{"check": "legible", "passed": True}, {"check": "not_expired", "passed": True}],
    )
    assert validate_result(result([doc(), licence], duration={"applicable": False})) == []


def test_type_mismatch_is_invalid_with_the_detected_type():
    mismatch = doc(
        expected_type="bank_statement",
        verdict="invalid",
        checks=[{"check": "type_match", "passed": False, "detail": "detected pan_card"}],
        reasons=["type_mismatch"],
    )
    assert validate_result(result([mismatch], overall="invalid")) == []


def test_needs_review_with_an_unknown_type():
    unknown = doc(
        detected_type=None,
        time_model=None,
        verdict="needs_review",
        checks=[{"check": "type_identified", "passed": None}],
        review_comment="The document is not a type in the catalog. Check what it is.",
    )
    assert validate_result(result([unknown], overall="needs_review")) == []


def test_failed_duration_makes_the_statements_invalid():
    documents = [statement("sep.pdf", covered=False), statement("nov.pdf", covered=False)]
    bad = duration(passed=False, gaps=[{"from": "2026-10-01", "to": "2026-10-31"}])
    assert validate_result(result(documents, overall="invalid", duration=bad)) == []


# --- top level --------------------------------------------------------------------------------


def test_not_an_object():
    assert validate_result([]) == ["result: must be a JSON object"]


@pytest.mark.parametrize("field", ["overall", "summary", "documents"])
def test_required_top_level_fields(field):
    broken = result([doc()])
    del broken[field]
    assert_error(validate_result(broken), field)


def test_documents_cannot_be_empty():
    assert_error(validate_result(result([])), "documents")


def test_overall_must_be_an_allowed_value():
    assert_error(validate_result(result([doc()], overall="approved")), "overall")


@pytest.mark.parametrize(
    ("verdicts", "overall"),
    [
        (["valid", "valid"], "valid"),
        (["valid", "needs_review"], "needs_review"),
        (["needs_review", "invalid"], "invalid"),
        (["valid", "invalid"], "invalid"),
    ],
)
def test_overall_rule(verdicts, overall):
    assert vr.expected_overall(verdicts) == overall


def test_overall_inconsistent_with_the_documents():
    invalid = doc(
        verdict="invalid", checks=[{"check": "legible", "passed": False}], reasons=["illegible"]
    )
    assert_error(validate_result(result([doc(), invalid], overall="valid")), "overall: is valid")
    needs = doc(
        verdict="needs_review",
        checks=[{"check": "legible", "passed": None}],
        review_comment="Scan is too dark to read the number.",
    )
    assert_error(validate_result(result([doc(), needs], overall="valid")), "give needs_review")
    assert_error(validate_result(result([doc()], overall="invalid")), "give valid")


# --- document fields --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "field",
    [
        "file",
        "fingerprint",
        "expected_type",
        "detected_type",
        "duration_applicable",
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
        ("time_model", "forever"),
        ("fingerprint", "md5:abc"),
        ("duration_applicable", "no"),
        ("checks", []),
        ("checks", [{"check": "legible", "passed": "yes"}]),
        ("checks", [{"check": "legible", "passed": True}, {"check": "legible", "passed": True}]),
    ],
)
def test_bad_document_values(field, value):
    assert validate_result(result([doc(**{field: value})])) != []


def test_needs_review_requires_a_review_comment():
    needs = doc(verdict="needs_review", checks=[{"check": "legible", "passed": None}])
    assert_error(
        validate_result(result([needs], overall="needs_review")), "review_comment: required"
    )
    needs["review_comment"] = "   "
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
    assert_error(validate_result(result([doc(reasons=["expired"])])), "must be empty when valid")


def test_invalid_needs_a_reason_and_a_failed_check():
    no_reason = doc(verdict="invalid", checks=[{"check": "legible", "passed": False}])
    assert_error(validate_result(result([no_reason], overall="invalid")), "reasons: required")
    no_failure = doc(verdict="invalid", reasons=["expired"])
    assert_error(validate_result(result([no_failure], overall="invalid")), "failed check")


def test_an_undecided_check_cannot_give_a_decision():
    undecided = doc(checks=[{"check": "legible", "passed": None}])
    assert_error(validate_result(result([undecided])), "means needs_review")


def test_unknown_type_cannot_be_valid_or_invalid():
    guess = doc(detected_type=None, time_model=None)
    assert_error(validate_result(result([guess])), "must be needs_review")


def test_mismatch_must_be_invalid_with_type_mismatch():
    wrong = doc(expected_type="bank_statement")
    assert_error(validate_result(result([wrong])), "type_mismatch")
    stray = doc(
        verdict="invalid", checks=[{"check": "legible", "passed": False}], reasons=["type_mismatch"]
    )
    assert_error(validate_result(result([stray], overall="invalid")), "without a differing")


# --- time model -------------------------------------------------------------------------------


@pytest.mark.parametrize("check", ["not_expired", "recent_enough", "period_covered"])
def test_a_lifetime_document_gets_no_expiry_recency_or_period_check(check):
    lifetime = doc(checks=[{"check": "legible", "passed": True}, {"check": check, "passed": True}])
    assert_error(validate_result(result([lifetime])), f"must not have a {check} check")


@pytest.mark.parametrize("check", ["recent_enough", "period_covered"])
def test_an_expiring_document_gets_no_period_check(check):
    expiring = doc(
        detected_type="dea_registration",
        time_model="expiring",
        checks=[{"check": "not_expired", "passed": True}, {"check": check, "passed": True}],
    )
    assert_error(validate_result(result([expiring])), f"must not have a {check} check")


def test_duration_applicable_only_for_periodic():
    assert_error(
        validate_result(result([doc(duration_applicable=True)], duration=duration())),
        "true only for a periodic document",
    )


def test_periodic_without_a_duration_is_recency_only():
    recency_only = statement(
        duration_applicable=False,
        checks=[{"check": "legible", "passed": True}, {"check": "recent_enough", "passed": True}],
    )
    assert validate_result(result([recency_only])) == []
    with_cover = statement(duration_applicable=False)
    assert_error(validate_result(result([with_cover])), "needs duration_applicable true")


# --- duration block ---------------------------------------------------------------------------


def test_duration_required_when_a_document_is_duration_applicable():
    assert_error(validate_result(result([statement()])), "duration: required")


def test_not_applicable_form_is_refused_when_a_document_is_periodic():
    errors = validate_result(result([statement()], duration={"applicable": False}))
    assert_error(errors, "cannot be not applicable")


def test_not_applicable_form_is_exact():
    errors = validate_result(result([doc()], duration={"applicable": False, "passed": True}))
    assert_error(errors, "exactly")


def test_full_duration_needs_a_periodic_document():
    assert_error(validate_result(result([doc()], duration=duration())), "no document has")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("applies_to_type", ""),
        ("required_months", 0),
        ("required_months", "3"),
        ("required_months", True),
        ("covered_from", "Sep 2026"),
        ("gaps", [{"from": "2026-10-01"}]),
        ("passed", "yes"),
    ],
)
def test_bad_duration_values(field, value):
    errors = validate_result(result([statement()], duration=duration(**{field: value})))
    assert_error(errors, f"duration.{field}")


def test_duration_cannot_pass_with_gaps():
    bad = duration(gaps=[{"from": "2026-10-01", "to": "2026-10-31"}])
    assert_error(validate_result(result([statement()], duration=bad)), "while gaps are listed")


def test_period_covered_must_agree_with_duration_passed():
    errors = validate_result(result([statement()], duration=duration(passed=False)))
    assert_error(errors, "disagrees with duration.passed")


def test_duration_applies_to_the_type_of_the_applicable_documents():
    errors = validate_result(
        result([statement()], duration=duration(applies_to_type="utility_bill"))
    )
    assert_error(errors, "not of the type")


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
    assert len(examples) >= 4  # S1, S2, S3 and a needs_review example
    for example in examples:
        assert validate_result(example) == [], example["summary"]
    assert {example["overall"] for example in examples} == {"valid", "invalid", "needs_review"}
