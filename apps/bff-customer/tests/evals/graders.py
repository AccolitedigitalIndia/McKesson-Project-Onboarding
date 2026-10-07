"""Code + model graders for the L1.5 eval harness.

Mirrors the course pattern (`grade_syntax` + `grade_by_model`,
combined as a mean) from
`001_prompt_evals_complete.ipynb`. Two graders, one combined score:

- `grade_tool_call_shape` — code grader. Extracts the tool_use blocks
  from the response and checks the right tool was called with all its
  required arguments. Returns 10 (pass) or 0 (fail) — binary, like the
  course's `validate_python` / `validate_json` / `validate_regex`.
- `grade_by_model` — Haiku-graded JSON output. Given the workflow
  context, the case's solution criteria, and Claude's actual tool args,
  returns 1–10 plus structured reasoning.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from anthropic.types import Message
from app.llm.client import MODEL_HAIKU, call_claude
from app.llm.tools import extract_text, extract_tool_calls
from app.workflows.markdown_parser import WorkflowDefinition

from tests.evals.cases import CaseSpec

# Course pattern: code-grader returns 10 (pass) or 0 (fail). Keeping the
# scale identical to grade_by_model keeps the combined-score arithmetic
# simple — no normalization step.
SYNTAX_PASS = 10
SYNTAX_FAIL = 0

# Bound the model-grader output to keep cost predictable. Haiku's reasoning
# field is the long one; capping max_tokens here protects against the grader
# rambling and wasting budget on cases the under-test call already burned on.
_MODEL_GRADER_MAX_TOKENS = 1024


@dataclass(frozen=True)
class SyntaxGrade:
    score: int
    reason: str
    actual_tool: str | None
    actual_input: dict[str, Any] | None


@dataclass(frozen=True)
class ModelGrade:
    score: float
    strengths: list[str]
    weaknesses: list[str]
    reasoning: str


def grade_tool_call_shape(
    case: CaseSpec,
    response: Message,
    tools: list[dict[str, Any]],
) -> SyntaxGrade:
    """Code-grade a response against the case's expected tool + schema.

    Pass criteria:
      1. Exactly one tool call in the response.
      2. The tool name is acceptable for this case (matches
         `case.expected_tool` by default; matches any of
         `case.acceptable_tools` if set — useful when the workflow
         text legitimately permits more than one tool).
      3. Every key listed under the matched tool's
         `input_schema.required` is present in the actual input.

    The Anthropic API already rejects calls with type-violating
    inputs server-side, so deeper schema validation here would be
    redundant.
    """
    tool_calls = extract_tool_calls(response)

    if len(tool_calls) == 0:
        return SyntaxGrade(SYNTAX_FAIL, "no tool call in response", None, None)
    if len(tool_calls) > 1:
        names = [tc.name for tc in tool_calls]
        return SyntaxGrade(SYNTAX_FAIL, f"expected one tool call, got {names!r}", None, None)

    call = tool_calls[0]
    actual_input = call.input if isinstance(call.input, dict) else {}

    if not _is_tool_acceptable(call.name, case):
        return SyntaxGrade(
            SYNTAX_FAIL,
            _tool_mismatch_reason(call.name, case),
            call.name,
            actual_input,
        )

    schema = _input_schema_for(call.name, tools)
    if schema is None:
        return SyntaxGrade(
            SYNTAX_FAIL,
            f"tool {call.name!r} not in provided tool set",
            call.name,
            actual_input,
        )

    missing = [key for key in schema.get("required", []) if key not in actual_input]
    if missing:
        return SyntaxGrade(
            SYNTAX_FAIL,
            f"missing required tool args: {missing}",
            call.name,
            actual_input,
        )

    return SyntaxGrade(SYNTAX_PASS, "ok", call.name, actual_input)


def _is_tool_acceptable(call_name: str, case: CaseSpec) -> bool:
    """Pure tool-name match logic. Honors `acceptable_tools` when set,
    otherwise falls back to strict `expected_tool` equality.
    """
    if case.acceptable_tools is not None:
        return call_name in case.acceptable_tools
    return call_name == case.expected_tool


def _tool_mismatch_reason(call_name: str, case: CaseSpec) -> str:
    if case.acceptable_tools is not None:
        return (
            f"expected one of {case.acceptable_tools!r} (preferred "
            f"{case.expected_tool!r}), got {call_name!r}"
        )
    return f"expected tool {case.expected_tool!r}, got {call_name!r}"


def _input_schema_for(name: str, tools: list[dict[str, Any]]) -> dict[str, Any] | None:
    for tool in tools:
        if tool.get("name") == name:
            schema = tool.get("input_schema", {})
            return schema if isinstance(schema, dict) else None
    return None


def _build_grader_prompt(
    case: CaseSpec,
    syntax: SyntaxGrade,
    workflow_def: WorkflowDefinition,
) -> str:
    """Compose the user prompt the model grader receives.

    Pure string transformation, no I/O — extracted from
    `grade_by_model` so the prompt structure is unit-testable as
    a function rather than only via live API calls. Two notable
    structural choices:

    1. Reconstructs the exact user prompt the under-test model saw
       (with `<runtime_fields>` / `<runtime_metadata>` XML
       delimiters) instead of nesting case data inside a generic
       JSON envelope. The grounding sentence below the prompt
       anchors "only fields inside <runtime_fields> were provided"
       so the workflow's required-fields list can't leak into the
       grader's understanding of "the input."
    2. The expected-tool block adapts to `case.acceptable_tools`.
       When unset, single tool name (legacy behavior). When set,
       lists every acceptable tool plus an explicit non-penalty
       directive — without it, Haiku reads `Expected: X` and
       `Actual: Y` as a mismatch even when the case spec says Y is
       fine, dragging scores down on legitimately-multi-tool cases.
    """
    actual_tool_repr = (
        json.dumps(
            {"tool": syntax.actual_tool, "input": syntax.actual_input},
            indent=2,
            sort_keys=True,
        )
        if syntax.actual_tool is not None
        else "(no tool call — Claude responded with text only)"
    )

    # Format mirrors `_build_context_prompt` in workflows/runtime.py — small
    # duplication, but importing a private function from the production
    # package would couple the harness to its internal API.
    fields_json = json.dumps(case.context.fields, indent=2, sort_keys=True)
    metadata_json = json.dumps(case.context.metadata, indent=2, sort_keys=True)
    instruction = workflow_def.exception_instructions[case.exception_type]
    user_prompt_repr = (
        f"Exception type: {case.exception_type}\n\n"
        f"Instruction from workflow: {instruction}\n\n"
        f"<runtime_fields>\n{fields_json}\n</runtime_fields>\n\n"
        f"<runtime_metadata>\n{metadata_json}\n</runtime_metadata>"
    )

    expected_tool_block = _render_expected_tool_block(case)

    return (
        "You are evaluating an AI-generated tool call for a customer-"
        "onboarding workflow. The AI was given the user prompt below and "
        "asked to handle an exception by calling one of its tools. Grade "
        "how well the AI's tool call satisfies the test case's solution "
        "criteria.\n\n"
        "=== USER PROMPT THE AI SAW ===\n"
        f"{user_prompt_repr}\n\n"
        "Grounding: the customer provided EXACTLY the fields listed inside "
        "<runtime_fields> above — no others. The 'Required Fields' section "
        "of the workflow definition lists what the workflow EXPECTS, NOT "
        "what the customer provided. Do not treat any field as 'provided' "
        "unless it appears inside <runtime_fields>.\n\n"
        "=== WORKFLOW DEFINITION ===\n"
        f"{workflow_def.raw_markdown}\n\n"
        f"{expected_tool_block}\n"
        "=== SOLUTION CRITERIA ===\n"
        f"{case.solution_criteria}\n\n"
        "=== AI'S ACTUAL TOOL CALL ===\n"
        f"{actual_tool_repr}\n\n"
        "Respond with JSON in this exact shape:\n"
        "{\n"
        '  "strengths": [string, ...],   // 1-3 entries\n'
        '  "weaknesses": [string, ...],  // 1-3 entries (empty array if none)\n'
        '  "reasoning": string,          // 1-2 sentences\n'
        '  "score": number               // integer 1-10\n'
        "}\n"
        "Do not write anything outside the JSON object."
    )


def _render_expected_tool_block(case: CaseSpec) -> str:
    """Build the expected-tool section, branching on acceptable_tools.

    Single-tool form is the original behavior. The acceptable-tools
    form lists every valid tool and explicitly tells the grader not
    to penalize the AI for picking any of them — `expected_tool` is
    a reporting label, not a grading axis when alternates exist.
    """
    if case.acceptable_tools is None:
        return f"=== EXPECTED TOOL ===\n{case.expected_tool}\n"
    tools_list = ", ".join(case.acceptable_tools)
    return (
        "=== ACCEPTABLE TOOLS ===\n"
        f"Any of: {tools_list}\n"
        f"(Reporting preference: {case.expected_tool}. Do NOT score the "
        "response down for picking a different tool from this list — every "
        "tool above is a valid choice for this case per the workflow text.)\n"
    )


def grade_by_model(
    case: CaseSpec,
    syntax: SyntaxGrade,
    workflow_def: WorkflowDefinition,
) -> ModelGrade:
    """Model-grade a response with Haiku.

    Returns a 1–10 score plus structured reasoning. Mirrors the course's
    `grade_by_model` shape so future iterations can swap criteria
    without changing the runner.
    """
    prompt = _build_grader_prompt(case, syntax, workflow_def)

    # Course pattern: prefill the assistant turn with the opening code fence
    # and stop on the closing fence — Claude reliably emits valid JSON between.
    messages = [
        {"role": "user", "content": prompt},
        {"role": "assistant", "content": "```json"},
    ]
    response = call_claude(
        messages=messages,
        model=MODEL_HAIKU,
        max_tokens=_MODEL_GRADER_MAX_TOKENS,
        stop_sequences=["```"],
    )
    payload = _parse_grader_json(extract_text(response))

    return ModelGrade(
        score=_coerce_score(payload.get("score", 0)),
        strengths=list(payload.get("strengths", [])),
        weaknesses=list(payload.get("weaknesses", [])),
        reasoning=str(payload.get("reasoning", "")),
    )


def _parse_grader_json(raw_text: str) -> dict[str, Any]:
    """Parse the grader's JSON output. Falls back to a zero-score grade on
    parse failure rather than raising — a malformed grader response
    shouldn't sink an eval run that has otherwise valid data.
    """
    try:
        parsed = json.loads(raw_text.strip())
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    return {
        "score": 0,
        "strengths": [],
        "weaknesses": ["grader returned malformed JSON"],
        "reasoning": raw_text[:500],
    }


def _coerce_score(raw: Any) -> float:
    """Coerce the grader's score field into the [0, 10] band.

    Haiku doesn't always honor "respond with an integer 1-10":
    strings like "8.5/10" used to crash this call via float();
    out-of-range integers used to silently overflow the scale. Try
    in order: numeric → leading-number-from-string regex → 0.0.
    Always clamp the final value to [0, 10].
    """
    # bool is an int subclass — Python would happily coerce True → 1.0.
    # Fall through to 0 so a stray boolean reads as "no score" rather
    # than a meaningful one.
    if isinstance(raw, bool):
        return 0.0
    try:
        value = float(raw)
    except (TypeError, ValueError):
        if isinstance(raw, str):
            match = re.match(r"\s*([+-]?\d+(?:\.\d+)?)", raw)
            if match is None:
                return 0.0
            value = float(match.group(1))
        else:
            return 0.0
    return max(0.0, min(10.0, value))


def combine_scores(syntax: SyntaxGrade, model: ModelGrade) -> float:
    """Average the two graders. Course pattern."""
    return (syntax.score + model.score) / 2
