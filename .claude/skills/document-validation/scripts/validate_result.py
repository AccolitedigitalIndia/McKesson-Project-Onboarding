"""Check a document validation result against the output contract.

Usage:
    python validate_result.py RESULT.json
    python validate_result.py -            (read the result from standard input)

Prints {"ok": true|false, "errors": [...]}. Exit code 0 when the result is well formed,
1 when it is not, 2 when the input is not JSON. The contract is references/output-format.md;
types, time models and requirements come from references/document-types.md.
Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

import catalog as catalog_module
from catalog import Catalog

VERDICTS = ("valid", "invalid", "needs_review")
IDENTIFICATIONS = ("fresh", "from_memory")
# The time checks each time model may carry. Any other check name is free.
ALLOWED_TIME_CHECKS = {
    "lifetime": set(),
    "dated": {"recent_enough"},
    "periodic": {"period_covered", "recent_enough"},
    "annual": {"years_covered"},
    "forward": {"projection_covered"},
    "expiring": {"not_expired"},
}
TIME_CHECKS = set().union(*ALLOWED_TIME_CHECKS.values())
# Coverage across the documents of a type: its unit and its check, by time model.
COVERAGE = {
    "periodic": ("months", "period_covered"),
    "annual": ("fiscal_years", "years_covered"),
    "forward": ("projected_months", "projection_covered"),
}
COVERAGE_CHECKS = {check for _, check in COVERAGE.values()}
# The time check a valid document must carry, by time model. A periodic type whose catalog
# period is "within N days" (the brokerage statement) is checked on its date, not on coverage.
REQUIRED_TIME_CHECK = {
    "dated": "recent_enough",
    "periodic": "period_covered",
    "annual": "years_covered",
    "forward": "projection_covered",
}
_PERIOD_COUNT_RE = re.compile(r"^(\d+) (?:most recent|projected)\b")


def required_time_check(cat: Catalog, doc_type: str) -> str | None:
    """The time check every valid document of this type must carry (None for a lifetime type)."""
    entry = cat.types[doc_type]
    model = entry["time_model"]
    if model == "periodic" and not _PERIOD_COUNT_RE.match(entry["period"]):
        return "recent_enough"
    return REQUIRED_TIME_CHECK.get(model)


def required_count(cat: Catalog, doc_type: str) -> int | None:
    """How many months or years the catalog asks for, for a type that has a coverage entry."""
    if cat.types[doc_type]["time_model"] not in COVERAGE:
        return None
    match = _PERIOD_COUNT_RE.match(cat.types[doc_type]["period"])
    return int(match.group(1)) if match else None


_FINGERPRINT_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_date(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def expected_overall(verdicts: list[str], stated_met: list[bool | None] | None = None) -> str:
    """invalid beats needs_review beats valid. A stated requirement counts like a document."""
    stated_met = stated_met or []
    if "invalid" in verdicts or False in stated_met:
        return "invalid"
    if "needs_review" in verdicts or None in stated_met:
        return "needs_review"
    return "valid"


def _check_document(doc: Any, where: str, cat: Catalog, errors: list[str]) -> None:
    if not isinstance(doc, dict):
        errors.append(f"{where}: must be an object")
        return
    if not _is_text(doc.get("file")):
        errors.append(f"{where}.file: required")
    if not isinstance(doc.get("fingerprint"), str) or not _FINGERPRINT_RE.match(doc["fingerprint"]):
        errors.append(f"{where}.fingerprint: must be 'sha256:' followed by 64 hex digits")
    if "duration_applicable" in doc:
        errors.append(f"{where}.duration_applicable: no longer part of the result")

    verdict = doc.get("verdict")
    if verdict not in VERDICTS:
        errors.append(f"{where}.verdict: must be one of {', '.join(VERDICTS)}")
    if doc.get("identification") not in IDENTIFICATIONS:
        errors.append(f"{where}.identification: must be fresh or from_memory")

    for field in ("requirement", "expected_type", "detected_type"):
        if field not in doc:
            errors.append(f"{where}.{field}: required (null when there is none)")
    requirement = doc.get("requirement")
    expected, detected = doc.get("expected_type"), doc.get("detected_type")
    time_model = doc.get("time_model")
    if requirement is not None and requirement not in cat.requirements:
        errors.append(f"{where}.requirement: not a requirement of the catalog")
        requirement = None
    for field, value in (("expected_type", expected), ("detected_type", detected)):
        if value is not None and value not in cat.types:
            errors.append(f"{where}.{field}: not a type of the catalog")
    if expected is not None and expected not in cat.types:
        expected = None
    if detected is not None and detected not in cat.types:
        detected = None
    if (
        expected is not None
        and requirement is not None
        and expected not in cat.accepted_types(requirement)
    ):
        errors.append(f"{where}.expected_type: not a type accepted for {requirement}")

    reasons = doc.get("reasons")
    if not isinstance(reasons, list) or not all(_is_text(reason) for reason in reasons):
        errors.append(f"{where}.reasons: must be a list of text")
        reasons = []

    if detected is None:
        stated = expected is not None or requirement is not None
        if verdict == "valid" or (verdict == "invalid" and not stated):
            errors.append(f"{where}: a document with no detected_type must be needs_review")
        if verdict == "invalid" and stated and "type_mismatch" not in reasons:
            errors.append(
                f"{where}: with no detected_type, invalid is only for a type_mismatch (a "
                "look-alike of what was asked for)"
            )
        if time_model is not None:
            errors.append(f"{where}.time_model: must be null when detected_type is null")
    elif time_model != cat.types[detected]["time_model"]:
        errors.append(
            f"{where}.time_model: the catalog gives {detected} the time model "
            f"{cat.types[detected]['time_model']}"
        )

    checks = doc.get("checks")
    names: list[str] = []
    passed_values: list[Any] = []
    if not isinstance(checks, list) or not checks:
        errors.append(f"{where}.checks: must be a non-empty list")
    else:
        for index, check in enumerate(checks):
            at = f"{where}.checks[{index}]"
            if not isinstance(check, dict) or not _is_text(check.get("check")):
                errors.append(f"{at}: needs a 'check' name")
                continue
            if "passed" not in check or not (
                check["passed"] is None or isinstance(check["passed"], bool)
            ):
                errors.append(f"{at}.passed: must be true, false or null (could not be decided)")
            if "detail" in check and check["detail"] is not None and not _is_text(check["detail"]):
                errors.append(f"{at}.detail: must be text when present")
            names.append(check["check"])
            passed_values.append(check.get("passed"))
        if len(set(names)) != len(names):
            errors.append(f"{where}.checks: a check name appears more than once")

    if detected is not None and time_model in ALLOWED_TIME_CHECKS:
        for name in sorted((TIME_CHECKS & set(names)) - ALLOWED_TIME_CHECKS[time_model]):
            errors.append(f"{where}.checks: a {time_model} document must not have a {name} check")
        needed = required_time_check(cat, detected)
        if verdict == "valid" and needed is not None and needed not in names:
            errors.append(
                f"{where}.checks: a valid {detected} needs the {needed} check "
                "(run it with check_dates.py)"
            )
    elif detected is None:
        for name in sorted(TIME_CHECKS & set(names)):
            errors.append(f"{where}.checks: no time check without a detected_type ({name})")

    comment = doc.get("review_comment")
    if "review_comment" not in doc:
        errors.append(f"{where}.review_comment: required (null unless needs_review)")

    mismatch = False
    if detected is not None:
        if expected is not None and expected != detected:
            mismatch = True
        if requirement is not None and detected not in cat.accepted_types(requirement):
            mismatch = True
    elif "type_mismatch" in reasons:
        mismatch = True
    if mismatch and (verdict != "invalid" or "type_mismatch" not in reasons):
        errors.append(
            f"{where}: the detected type is not what was asked for, so the verdict must be "
            "invalid with reason type_mismatch"
        )
    if not mismatch and "type_mismatch" in reasons:
        errors.append(f"{where}.reasons: type_mismatch, but the detected type is accepted")

    if verdict == "valid":
        if any(value is not True for value in passed_values):
            errors.append(f"{where}: valid needs every check passed")
        if reasons:
            errors.append(f"{where}.reasons: must be empty when valid")
    elif verdict == "invalid":
        if not reasons:
            errors.append(f"{where}.reasons: required when invalid")
        if passed_values and not any(value is False for value in passed_values):
            errors.append(f"{where}: invalid needs at least one failed check")
    elif verdict == "needs_review":
        if not _is_text(comment):
            errors.append(f"{where}.review_comment: required when needs_review")
    if verdict in ("valid", "invalid"):
        if comment is not None:
            errors.append(f"{where}.review_comment: must be null unless needs_review")
        if any(value is None for value in passed_values):
            errors.append(f"{where}: a check that could not be decided means needs_review")


def _coverage_checks(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        check["check"]: check.get("passed")
        for check in doc.get("checks") or []
        if isinstance(check, dict) and check.get("check") in COVERAGE_CHECKS
    }


def _check_coverage(
    result: dict[str, Any], docs: list[dict[str, Any]], cat: Catalog, errors: list[str]
) -> dict[str, Any]:
    """Check the coverage list. Returns type -> passed for the entries that are well formed."""
    if "duration" in result:
        errors.append("duration: replaced by the coverage list")
    entries = result.get("coverage", [])
    by_type: dict[str, Any] = {}
    if not isinstance(entries, list):
        errors.append("coverage: must be a list")
        entries = []
    for index, entry in enumerate(entries):
        at = f"coverage[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{at}: must be an object")
            continue
        doc_type = entry.get("applies_to_type")
        if doc_type not in cat.types:
            errors.append(f"{at}.applies_to_type: not a type of the catalog")
            continue
        if doc_type in by_type:
            errors.append(f"{at}: a second coverage entry for {doc_type}")
            continue
        model = cat.types[doc_type]["time_model"]
        if model not in COVERAGE:
            errors.append(f"{at}: {doc_type} is {model} and has no coverage")
            continue
        unit, check_name = COVERAGE[model]
        if entry.get("unit") != unit:
            errors.append(f"{at}.unit: must be {unit} for {doc_type}")
        required = entry.get("required")
        if not isinstance(required, int) or isinstance(required, bool) or required < 1:
            errors.append(f"{at}.required: must be a whole number, 1 or more")
        else:
            wanted = required_count(cat, doc_type)
            # Annual types may need fewer years than the catalog (a business open less than
            # two years); the others need exactly what the catalog asks for.
            if wanted is not None and (
                required > wanted if model == "annual" else required != wanted
            ):
                errors.append(f"{at}.required: the catalog asks {wanted} {unit} for {doc_type}")
        for field in ("covered_from", "covered_to"):
            if field not in entry or not (entry[field] is None or _is_date(entry[field])):
                errors.append(f"{at}.{field}: must be a date as YYYY-MM-DD, or null")
        gaps = entry.get("gaps")
        if not isinstance(gaps, list) or not all(
            isinstance(gap, dict) and _is_date(gap.get("from")) and _is_date(gap.get("to"))
            for gap in gaps
        ):
            errors.append(f"{at}.gaps: must be a list of {{from, to}} dates")
            gaps = []
        passed = entry.get("passed")
        if "passed" not in entry or not (passed is None or isinstance(passed, bool)):
            errors.append(f"{at}.passed: must be true, false or null")
            continue
        if passed is True and gaps:
            errors.append(f"{at}: passed cannot be true while gaps are listed")
        by_type[doc_type] = passed

        of_type = [doc for doc in docs if doc.get("detected_type") == doc_type]
        if not of_type:
            errors.append(f"{at}: no document of type {doc_type}")
        for doc in of_type:
            marks = _coverage_checks(doc)
            if check_name in marks and marks[check_name] != passed:
                errors.append(
                    f"{at}: {check_name} on {doc.get('file', '?')} disagrees with the coverage"
                )

    for doc in docs:
        doc_type = doc.get("detected_type")
        if _coverage_checks(doc) and doc_type in cat.types and doc_type not in by_type:
            errors.append(
                f"coverage: {doc.get('file', '?')} has a coverage check but there is no "
                f"coverage entry for {doc_type}"
            )
    return by_type


def _check_requirements(
    result: dict[str, Any],
    docs: list[dict[str, Any]],
    coverage: dict[str, Any],
    cat: Catalog,
    errors: list[str],
) -> list[bool | None]:
    """Check the requirements list. Returns `met` of the stated requirements."""
    entries = result.get("requirements")
    if not isinstance(entries, list):
        errors.append("requirements: must be a list (empty when no document has a requirement)")
        return []
    verdict_of = {doc.get("file"): doc.get("verdict") for doc in docs}
    type_of = {doc.get("file"): doc.get("detected_type") for doc in docs}
    seen: set[str] = set()
    stated_met: list[bool | None] = []
    for index, entry in enumerate(entries):
        at = f"requirements[{index}]"
        if not isinstance(entry, dict) or entry.get("requirement") not in cat.requirements:
            errors.append(f"{at}.requirement: not a requirement of the catalog")
            continue
        name = entry["requirement"]
        if name in seen:
            errors.append(f"{at}: a second entry for {name}")
            continue
        seen.add(name)
        if not isinstance(entry.get("stated"), bool):
            errors.append(f"{at}.stated: must be true or false")
        met = entry.get("met")
        if "met" not in entry or not (met is None or isinstance(met, bool)):
            errors.append(f"{at}.met: must be true, false or null")
            continue
        files = entry.get("files")
        if not isinstance(files, list) or not all(name_ in verdict_of for name_ in files):
            errors.append(f"{at}.files: must list files of this result")
            files = []
        if entry.get("detail") is not None and not _is_text(entry.get("detail")):
            errors.append(f"{at}.detail: must be text or null")
        if met is not True and not _is_text(entry.get("detail")):
            errors.append(f"{at}.detail: required when the requirement is not met")
        for doc in docs:
            if doc.get("requirement") == name and doc.get("file") not in files:
                errors.append(f"{at}.files: {doc.get('file', '?')} was uploaded for {name}")

        valid_types = {type_of[file] for file in files if verdict_of[file] == "valid"}
        satisfied = [
            alternative
            for alternative in cat.requirements[name]
            if all(
                item in valid_types
                and coverage.get(item) is not False
                # A type that has coverage needs a coverage entry: a missing one is not met.
                and (item in coverage or required_count(cat, item) is None)
                for item in alternative
            )
        ]
        if met is True and not satisfied:
            errors.append(
                f"{at}: met is true, but the valid documents do not make up any accepted "
                f"alternative for {name}"
            )
        if met is True and any(
            coverage.get(item) is None and item in coverage
            for alternative in satisfied
            for item in alternative
        ):
            errors.append(f"{at}: met cannot be true while its coverage is undecided")
        if entry.get("stated") is True:
            stated_met.append(met)

    for doc in docs:
        name = doc.get("requirement")
        if name in cat.requirements and name not in seen:
            errors.append(f"requirements: no entry for {name} ({doc.get('file', '?')})")
    return stated_met


def validate_result(result: Any, cat: Catalog | None = None) -> list[str]:
    """Every way the result breaks the contract. An empty list means it is well formed."""
    errors: list[str] = []
    if not isinstance(result, dict):
        return ["result: must be a JSON object"]
    cat = cat or catalog_module.load()
    if result.get("overall") not in VERDICTS:
        errors.append(f"overall: must be one of {', '.join(VERDICTS)}")
    if not _is_text(result.get("summary")):
        errors.append("summary: required")
    documents = result.get("documents")
    if not isinstance(documents, list) or not documents:
        errors.append("documents: must be a non-empty list")
        return errors
    for index, doc in enumerate(documents):
        _check_document(doc, f"documents[{index}]", cat, errors)
    docs = [doc for doc in documents if isinstance(doc, dict)]
    names = [doc.get("file") for doc in docs]
    if len(set(names)) != len(names):
        errors.append("documents: a file name appears more than once")
    coverage = _check_coverage(result, docs, cat, errors)
    stated_met = _check_requirements(result, docs, coverage, cat, errors)

    verdicts = [doc.get("verdict") for doc in docs]
    if all(verdict in VERDICTS for verdict in verdicts) and result.get("overall") in VERDICTS:
        want = expected_overall(verdicts, stated_met)
        if result["overall"] != want:
            errors.append(
                f"overall: is {result['overall']} but the documents and the stated "
                f"requirements give {want}"
            )
    return errors


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] in {"-h", "--help"}:
        print(__doc__)
        return 2
    try:
        text = sys.stdin.read() if argv[0] == "-" else Path(argv[0]).read_text(encoding="utf-8")
        result = json.loads(text)
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "errors": [f"cannot read the result as JSON: {exc}"]}))
        return 2
    errors = validate_result(result)
    print(json.dumps({"ok": not errors, "errors": errors}, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
