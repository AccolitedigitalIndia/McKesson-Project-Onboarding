"""Live-API eval suite for the verify_customer_data workflow.

Each parametrized case calls evaluate_exception() with a synthetic
customer profile, runs both the code-grader (tool-call shape) and the
Haiku model-grader (semantic match against `solution_criteria`), and
fails the test if the combined score falls below the case threshold.

Run with:
    pytest -m evals tests/evals/test_verify_customer_data.py
"""

from __future__ import annotations

import pytest

from tests.evals.cases import CaseSpec, load_cases
from tests.evals.runner import EvalResult, run_test_case

_CASES = load_cases("verify_customer_data")


@pytest.mark.evals
@pytest.mark.parametrize("case", _CASES, ids=[c.case_id for c in _CASES])
def test_verify_customer_data_case(case: CaseSpec, eval_session_results: list[EvalResult]) -> None:
    result = run_test_case(case)
    eval_session_results.append(result)

    if not result.passed:
        # Surface the grader's reasoning + actual tool args in the
        # assertion message so the failing test is debuggable from the
        # pytest output alone, without grepping the JSON artifact.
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
