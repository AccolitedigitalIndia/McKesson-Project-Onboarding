"""Live-API eval suite for the classify_archetype workflow.

Mirrors test_verify_customer_data.py but drives the
ambiguous_archetype path that backs `POST /intake/classify`'s LLM
fallback. Each case expects either `commit_archetype` (signals are
sufficient to classify) or `request_clarification` (genuinely
ambiguous — ask the user).

Run with:
    pytest -m evals tests/evals/test_classify_archetype.py
"""

from __future__ import annotations

import pytest

from tests.evals.cases import CaseSpec, load_cases
from tests.evals.runner import EvalResult, run_test_case

_CASES = load_cases("classify_archetype")


@pytest.mark.evals
@pytest.mark.parametrize("case", _CASES, ids=[c.case_id for c in _CASES])
def test_classify_archetype_case(case: CaseSpec, eval_session_results: list[EvalResult]) -> None:
    result = run_test_case(case)
    eval_session_results.append(result)

    if not result.passed:
        pytest.fail(
            f"\nCase: {case.case_id}\n"
            f"Combined score: {result.combined_score} "
            f"(threshold: {result.threshold})\n"
            f"Syntax: {result.syntax_score} — {result.syntax_reason}\n"
            f"Model: {result.model_score} — {result.model_reasoning}\n"
            f"Expected tool: {result.expected_tool}\n"
            f"Actual tool:   {result.actual_tool}\n"
            f"Actual input:  {result.actual_input}",
            pytrace=False,
        )
