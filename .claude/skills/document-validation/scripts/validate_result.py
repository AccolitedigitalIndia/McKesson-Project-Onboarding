"""Check a document validation result against the output contract.

Usage:
    python validate_result.py RESULT.json
    python validate_result.py -            (read the result from standard input)

Prints {"ok": true|false, "errors": [...]}. Exit code 0 when the result is well formed,
1 when it is not, 2 when the input is not JSON. The contract is references/output-format.md.
Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

VERDICTS = ("valid", "invalid", "needs_review")
TIME_MODELS = ("lifetime", "expiring", "periodic")
IDENTIFICATIONS = ("fresh", "from_memory")
# The time checks each time model may carry. Any other check name is free.
TIME_CHECKS = {"not_expired", "recent_enough", "period_covered"}
ALLOWED_TIME_CHECKS = {
    "lifetime": set(),
    "expiring": {"not_expired"},
    "periodic": {"recent_enough", "period_covered"},
}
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


def expected_overall(verdicts: list[str]) -> str:
    """invalid beats needs_review beats valid."""
    if "invalid" in verdicts:
        return "invalid"
    if "needs_review" in verdicts:
        return "needs_review"
    return "valid"


def _check_document(doc: Any, where: str, errors: list[str]) -> None:
    if not isinstance(doc, dict):
        errors.append(f"{where}: must be an object")
        return
    if not _is_text(doc.get("file")):
        errors.append(f"{where}.file: required")
    if not isinstance(doc.get("fingerprint"), str) or not _FINGERPRINT_RE.match(doc["fingerprint"]):
        errors.append(f"{where}.fingerprint: must be 'sha256:' followed by 64 hex digits")

    verdict = doc.get("verdict")
    if verdict not in VERDICTS:
        errors.append(f"{where}.verdict: must be one of {', '.join(VERDICTS)}")
    if doc.get("identification") not in IDENTIFICATIONS:
        errors.append(f"{where}.identification: must be fresh or from_memory")
    if not isinstance(doc.get("duration_applicable"), bool):
        errors.append(f"{where}.duration_applicable: must be true or false")

    for field in ("expected_type", "detected_type"):
        if field not in doc:
            errors.append(f"{where}.{field}: required (null when there is none)")
        elif doc[field] is not None and not _is_text(doc[field]):
            errors.append(f"{where}.{field}: must be a type name or null")
    expected, detected = doc.get("expected_type"), doc.get("detected_type")
    time_model = doc.get("time_model")

    if detected is None:
        if verdict in ("valid", "invalid"):
            errors.append(f"{where}: a document with no detected_type must be needs_review")
        if time_model is not None:
            errors.append(f"{where}.time_model: must be null when detected_type is null")
    elif time_model not in TIME_MODELS:
        errors.append(f"{where}.time_model: must be one of {', '.join(TIME_MODELS)}")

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

    if time_model in TIME_MODELS:
        extra = (TIME_CHECKS & set(names)) - ALLOWED_TIME_CHECKS[time_model]
        for name in sorted(extra):
            errors.append(f"{where}.checks: a {time_model} document must not have a {name} check")
    if doc.get("duration_applicable") is True and time_model != "periodic":
        errors.append(f"{where}.duration_applicable: true only for a periodic document")
    if doc.get("duration_applicable") is False and "period_covered" in names:
        errors.append(f"{where}.checks: period_covered needs duration_applicable true")

    reasons = doc.get("reasons")
    if not isinstance(reasons, list) or not all(_is_text(reason) for reason in reasons):
        errors.append(f"{where}.reasons: must be a list of text")
        reasons = []
    comment = doc.get("review_comment")
    if "review_comment" not in doc:
        errors.append(f"{where}.review_comment: required (null unless needs_review)")

    mismatch = expected is not None and detected is not None and expected != detected
    if mismatch and (verdict != "invalid" or "type_mismatch" not in reasons):
        errors.append(
            f"{where}: detected_type differs from expected_type, so the verdict must be "
            "invalid with reason type_mismatch"
        )
    if not mismatch and "type_mismatch" in reasons:
        errors.append(f"{where}.reasons: type_mismatch without a differing detected_type")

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


def _check_duration(result: dict[str, Any], documents: list[Any], errors: list[str]) -> None:
    docs = [doc for doc in documents if isinstance(doc, dict)]
    applicable = [doc for doc in docs if doc.get("duration_applicable") is True]
    if "duration" not in result or result["duration"] is None:
        if applicable:
            errors.append("duration: required when a document has duration_applicable true")
        return
    duration = result["duration"]
    if not isinstance(duration, dict):
        errors.append("duration: must be an object")
        return

    if duration.get("applicable") is False:
        if set(duration) != {"applicable"}:
            errors.append('duration: the not-applicable form is exactly {"applicable": false}')
        if any(doc.get("time_model") == "periodic" for doc in docs):
            errors.append("duration: cannot be not applicable when a document is periodic")
        if applicable:
            errors.append("duration: not applicable, so no document may be duration_applicable")
        return

    if not applicable:
        errors.append("duration: given in full, but no document has duration_applicable true")
    if not _is_text(duration.get("applies_to_type")):
        errors.append("duration.applies_to_type: required")
    months = duration.get("required_months")
    if not isinstance(months, int) or isinstance(months, bool) or months < 1:
        errors.append("duration.required_months: must be a whole number, 1 or more")
    for field in ("covered_from", "covered_to"):
        if field not in duration or not (duration[field] is None or _is_date(duration[field])):
            errors.append(f"duration.{field}: must be a date as YYYY-MM-DD, or null")
    gaps = duration.get("gaps")
    if not isinstance(gaps, list) or not all(
        isinstance(gap, dict) and _is_date(gap.get("from")) and _is_date(gap.get("to"))
        for gap in gaps
    ):
        errors.append("duration.gaps: must be a list of {from, to} dates")
        gaps = []
    passed = duration.get("passed")
    if not isinstance(passed, bool):
        errors.append("duration.passed: must be true or false")
        return
    if passed and gaps:
        errors.append("duration: passed cannot be true while gaps are listed")

    for doc in applicable:
        name = doc.get("file", "?")
        if doc.get("detected_type") != duration.get("applies_to_type"):
            errors.append(f"duration: {name} is not of the type the duration applies to")
        covered = [
            check.get("passed")
            for check in doc.get("checks") or []
            if isinstance(check, dict) and check.get("check") == "period_covered"
        ]
        if not covered:
            errors.append(
                f"duration: {name} is duration_applicable but has no period_covered check"
            )
        elif covered[0] is not None and covered[0] != passed:
            errors.append(f"duration: period_covered on {name} disagrees with duration.passed")


def validate_result(result: Any) -> list[str]:
    """Every way the result breaks the contract. An empty list means it is well formed."""
    errors: list[str] = []
    if not isinstance(result, dict):
        return ["result: must be a JSON object"]
    if result.get("overall") not in VERDICTS:
        errors.append(f"overall: must be one of {', '.join(VERDICTS)}")
    if not _is_text(result.get("summary")):
        errors.append("summary: required")
    documents = result.get("documents")
    if not isinstance(documents, list) or not documents:
        errors.append("documents: must be a non-empty list")
        return errors
    for index, doc in enumerate(documents):
        _check_document(doc, f"documents[{index}]", errors)
    _check_duration(result, documents, errors)

    verdicts = [doc.get("verdict") for doc in documents if isinstance(doc, dict)]
    if all(verdict in VERDICTS for verdict in verdicts) and result.get("overall") in VERDICTS:
        want = expected_overall(verdicts)
        if result["overall"] != want:
            errors.append(f"overall: is {result['overall']} but the document verdicts give {want}")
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
