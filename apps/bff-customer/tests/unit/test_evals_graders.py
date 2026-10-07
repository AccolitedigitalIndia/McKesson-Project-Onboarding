"""Unit tests for L1.5 grader logic that doesn't require live API.

The model grader (`grade_by_model`) calls Haiku and is exercised
by the live eval suite, so its end-to-end behavior stays out of
the default `pytest` run. Everything here is pure: tool-name
matching, score coercion, and the grader's prompt-string
construction. Coverage focuses on:

- `acceptable_tools` per-case override (cross_field_conflict and
  similar cases where the workflow text legitimately permits more
  than one tool).
- Score coercion for Haiku's drift from the requested 1-10 shape.
- Grader-prompt branches on acceptable_tools so Haiku doesn't read
  `Expected: X` / `Actual: Y` as a mismatch on cases where both
  are valid.
"""

from __future__ import annotations

from typing import Any

from anthropic.types import Message, ToolUseBlock, Usage
from app.llm.workflow_tools import default_workflow_tools
from app.workflows.markdown_parser import WorkflowDefinition

from tests.evals.cases import CaseContext, CaseSpec
from tests.evals.graders import (
    SYNTAX_FAIL,
    SYNTAX_PASS,
    SyntaxGrade,
    _build_grader_prompt,
    _coerce_score,
    _is_tool_acceptable,
    grade_tool_call_shape,
)


def _make_case(
    *,
    expected_tool: str = "suggest_next_steps",
    acceptable_tools: list[str] | None = None,
) -> CaseSpec:
    return CaseSpec(
        case_id="t",
        workflow="verify_customer_data",
        archetype="independent_pharmacy",
        exception_type="missing_required_field",
        context=CaseContext(fields={}, metadata={}),
        expected_tool=expected_tool,
        acceptable_tools=acceptable_tools,
        solution_criteria="x",
    )


def _make_response(tool_name: str, tool_input: dict[str, Any]) -> Message:
    return Message(
        id="msg_test",
        type="message",
        role="assistant",
        model="claude-sonnet-4-test",
        content=[
            ToolUseBlock(
                id="tu_test",
                type="tool_use",
                name=tool_name,
                input=tool_input,
            )
        ],
        stop_reason="tool_use",
        stop_sequence=None,
        usage=Usage(input_tokens=10, output_tokens=5),
    )


# Realistic suggest_next_steps payload — the tool's required fields
# (summary + steps) per default_workflow_tools().
_SUGGEST_INPUT = {
    "summary": "DEA is missing.",
    "steps": ["Obtain DEA registration certificate."],
    "can_defer": False,
}
_CLARIFY_INPUT = {
    "field": "state",
    "question": "Which is your primary site of business?",
}


class TestIsToolAcceptable:
    def test_falls_back_to_expected_tool_when_acceptable_unset(self) -> None:
        case = _make_case(expected_tool="suggest_next_steps")
        assert _is_tool_acceptable("suggest_next_steps", case) is True
        assert _is_tool_acceptable("request_clarification", case) is False

    def test_honors_acceptable_tools_list(self) -> None:
        case = _make_case(
            expected_tool="suggest_next_steps",
            acceptable_tools=["suggest_next_steps", "request_clarification"],
        )
        assert _is_tool_acceptable("suggest_next_steps", case) is True
        assert _is_tool_acceptable("request_clarification", case) is True
        assert _is_tool_acceptable("commit_archetype", case) is False

    def test_empty_acceptable_tools_rejects_everything(self) -> None:
        # An explicit empty list expresses "no tool is acceptable" —
        # weird shape but fall-through-to-expected_tool would mask the
        # author's intent. Honor what was set.
        case = _make_case(
            expected_tool="suggest_next_steps",
            acceptable_tools=[],
        )
        assert _is_tool_acceptable("suggest_next_steps", case) is False


class TestGradeToolCallShapeWithAcceptableTools:
    def test_alternate_tool_passes_when_in_acceptable_list(self) -> None:
        # Regression guard: pre-acceptable_tools, this returned 0/10
        # because the model picked request_clarification when
        # expected_tool was suggest_next_steps. Now passes.
        case = _make_case(
            expected_tool="suggest_next_steps",
            acceptable_tools=["suggest_next_steps", "request_clarification"],
        )
        response = _make_response("request_clarification", _CLARIFY_INPUT)
        grade = grade_tool_call_shape(case, response, default_workflow_tools())
        assert grade.score == SYNTAX_PASS
        assert grade.actual_tool == "request_clarification"

    def test_strict_match_still_works_when_acceptable_unset(self) -> None:
        case = _make_case(expected_tool="suggest_next_steps", acceptable_tools=None)
        response = _make_response("suggest_next_steps", _SUGGEST_INPUT)
        grade = grade_tool_call_shape(case, response, default_workflow_tools())
        assert grade.score == SYNTAX_PASS

    def test_unrelated_tool_still_fails_with_acceptable_set(self) -> None:
        case = _make_case(
            expected_tool="suggest_next_steps",
            acceptable_tools=["suggest_next_steps", "request_clarification"],
        )
        response = _make_response("commit_archetype", {"archetype": "other"})
        grade = grade_tool_call_shape(case, response, default_workflow_tools())
        assert grade.score == SYNTAX_FAIL
        # Reason mentions both the acceptable list and the preferred
        # so a developer reading a failed eval can tell which axis
        # produced the failure.
        assert "request_clarification" in grade.reason
        assert "commit_archetype" in grade.reason

    def test_strict_mismatch_reason_unchanged(self) -> None:
        case = _make_case(expected_tool="suggest_next_steps")
        response = _make_response("request_clarification", _CLARIFY_INPUT)
        grade = grade_tool_call_shape(case, response, default_workflow_tools())
        assert grade.score == SYNTAX_FAIL
        assert "expected tool 'suggest_next_steps'" in grade.reason
        assert "got 'request_clarification'" in grade.reason


class TestCoerceScore:
    """Defensive coercion of the model grader's score field. Haiku
    drifts from the requested 1-10 integer shape often enough that
    `float()` directly is a real crash risk; out-of-range numbers
    used to silently inflate the combined score.
    """

    def test_int_in_range_passes_through(self) -> None:
        assert _coerce_score(8) == 8.0

    def test_float_in_range_passes_through(self) -> None:
        assert _coerce_score(8.5) == 8.5

    def test_numeric_string_is_parsed(self) -> None:
        assert _coerce_score("8") == 8.0
        assert _coerce_score("8.5") == 8.5

    def test_fractional_string_form_extracts_leading_number(self) -> None:
        # "8/10" used to crash via float(); now extracts the 8.
        assert _coerce_score("8/10") == 8.0
        assert _coerce_score("8.5/10") == 8.5
        assert _coerce_score("9 out of 10") == 9.0

    def test_above_range_clamps_to_ten(self) -> None:
        assert _coerce_score(15) == 10.0
        assert _coerce_score("99") == 10.0

    def test_below_range_clamps_to_zero(self) -> None:
        assert _coerce_score(-3) == 0.0
        assert _coerce_score("-5") == 0.0

    def test_unparseable_string_falls_back_to_zero(self) -> None:
        assert _coerce_score("excellent") == 0.0
        assert _coerce_score("") == 0.0

    def test_none_falls_back_to_zero(self) -> None:
        assert _coerce_score(None) == 0.0

    def test_bool_does_not_smuggle_through_as_one(self) -> None:
        # Python's int subclass relationship would let `True` coerce
        # to 1.0 — confusing as a meaningful score. Force 0.
        assert _coerce_score(True) == 0.0
        assert _coerce_score(False) == 0.0


# Minimal WorkflowDefinition fixture for prompt-construction tests.
# raw_markdown stays small — these tests assert on the
# expected-tool block, not the workflow body.
_MINIMAL_WORKFLOW = WorkflowDefinition(
    name="Test Workflow",
    required_fields=["legal_name"],
    validation_rules={},
    exception_instructions={
        "missing_required_field": "Identify the missing field and propose next steps.",
        "cross_field_conflict": "Identify the conflict and propose a resolution.",
    },
    raw_markdown="# Workflow: Test Workflow\n\n## Required Fields\n- legal_name\n",
)

_PASS_SYNTAX = SyntaxGrade(
    score=SYNTAX_PASS,
    reason="ok",
    actual_tool="suggest_next_steps",
    actual_input={"summary": "x", "steps": ["y"], "can_defer": False},
)


class TestBuildGraderPrompt:
    """The grader prompt's tool block branches on `acceptable_tools`.
    Without the branch, Haiku reads `Expected: X` and `Actual: Y` as
    a mismatch on cases where both are valid per the workflow text,
    which silently drags scores down on alternate-tool runs.
    """

    def test_single_tool_branch_renders_legacy_block(self) -> None:
        case = _make_case(expected_tool="suggest_next_steps", acceptable_tools=None)
        prompt = _build_grader_prompt(case, _PASS_SYNTAX, _MINIMAL_WORKFLOW)
        assert "=== EXPECTED TOOL ===" in prompt
        assert "suggest_next_steps" in prompt
        # The non-penalty directive should NOT appear when there's
        # only one valid tool — using it would imply the AI has
        # latitude it doesn't actually have.
        assert "Do NOT score" not in prompt
        assert "ACCEPTABLE TOOLS" not in prompt

    def test_acceptable_tools_branch_lists_alternates_and_disables_penalty(
        self,
    ) -> None:
        case = _make_case(
            expected_tool="suggest_next_steps",
            acceptable_tools=["suggest_next_steps", "request_clarification"],
        )
        prompt = _build_grader_prompt(case, _PASS_SYNTAX, _MINIMAL_WORKFLOW)
        assert "=== ACCEPTABLE TOOLS ===" in prompt
        assert "suggest_next_steps" in prompt
        assert "request_clarification" in prompt
        # Explicit non-penalty directive — the whole point of the
        # branch.
        assert "Do NOT score" in prompt
        # Reporting label is preserved (not silently swapped).
        assert "Reporting preference: suggest_next_steps" in prompt
        # Legacy single-tool header should NOT also render.
        assert "=== EXPECTED TOOL ===" not in prompt

    def test_runtime_fields_grounding_present_in_both_branches(self) -> None:
        # Regression guard: the grounding sentence is what kills the
        # required-fields hallucination. Don't let a refactor drop it.
        case_a = _make_case(expected_tool="suggest_next_steps")
        case_b = _make_case(
            expected_tool="suggest_next_steps",
            acceptable_tools=["suggest_next_steps", "request_clarification"],
        )
        for case in (case_a, case_b):
            prompt = _build_grader_prompt(case, _PASS_SYNTAX, _MINIMAL_WORKFLOW)
            assert "<runtime_fields>" in prompt
            assert "<runtime_metadata>" in prompt
            assert (
                "Do not treat any field as 'provided' unless it appears inside <runtime_fields>"
            ) in prompt
