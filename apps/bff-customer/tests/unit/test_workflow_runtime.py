"""Tests for L1.3 Markdown workflow runtime.

Covers markdown_parser, runtime.resolve() (deterministic), and
runtime.evaluate_exception() (with mocked Claude client).
"""

from __future__ import annotations

import json
import time
from unittest.mock import MagicMock, patch

import pytest
from anthropic.types import Message, TextBlock, Usage
from app.llm.workflow_tools import (
    default_workflow_tools,
    request_clarification_tool,
    suggest_next_steps_tool,
)
from app.workflows.markdown_parser import WorkflowDefinition, parse_markdown
from app.workflows.runtime import (
    WorkflowContext,
    evaluate_exception,
    evaluate_exception_via_loop,
    resolve,
)

# --- Fixtures ---

SAMPLE_WORKFLOW_MD = """# Workflow: Verify Customer Data

## Required Fields
- legal_name
- tax_id
- dea (when archetype is independent_pharmacy)

## Validation Rules
- tax_id: matches `\\d{2}-\\d{7}`
- dea: matches `[A-Z]{2}\\d{7}`

## Exceptions

### missing_required_field
Identify which field is missing and suggest next steps for the user.

### invalid_format
Explain the expected format plainly. Suggest the closest likely correct value.
"""


@pytest.fixture()
def workflow_def() -> WorkflowDefinition:
    return parse_markdown(SAMPLE_WORKFLOW_MD)


# --- Parser tests ---


class TestParseMarkdown:
    def test_name_extracted(self, workflow_def: WorkflowDefinition) -> None:
        assert workflow_def.name == "Verify Customer Data"

    def test_required_fields_stripped_of_conditions(self, workflow_def: WorkflowDefinition) -> None:
        assert workflow_def.required_fields == ["legal_name", "tax_id", "dea"]

    def test_validation_rules_keyed_by_field(self, workflow_def: WorkflowDefinition) -> None:
        assert workflow_def.validation_rules == {
            "tax_id": "matches `\\d{2}-\\d{7}`",
            "dea": "matches `[A-Z]{2}\\d{7}`",
        }

    def test_exceptions_parsed_with_body(self, workflow_def: WorkflowDefinition) -> None:
        instructions = workflow_def.exception_instructions
        assert set(instructions.keys()) == {"missing_required_field", "invalid_format"}
        assert "Identify which field" in instructions["missing_required_field"]

    def test_missing_title_raises(self) -> None:
        with pytest.raises(ValueError, match="must begin with"):
            parse_markdown("## Just a section\n- item")

    def test_oversized_markdown_raises(self) -> None:
        oversized = "# Workflow: X\n" + ("a" * 64_001)
        with pytest.raises(ValueError, match="exceeds"):
            parse_markdown(oversized)

    def test_trailing_header_without_newline_does_not_corrupt_body(self) -> None:
        """Guards against text.find('\\n', ...) returning -1, which would make
        content_start wrap to 0 and splice the preamble into the body."""
        # H3 at EOF with no trailing newline; body should be empty.
        md = "# Workflow: X\n## Exceptions\n### empty_case"
        wf = parse_markdown(md)
        assert wf.exception_instructions == {}

        # Same at H2 level.
        md2 = "# Workflow: Y\n## Required Fields"
        wf2 = parse_markdown(md2)
        assert wf2.required_fields == []

    def test_minimal_workflow(self) -> None:
        wf = parse_markdown("# Workflow: Empty\n")
        assert wf.name == "Empty"
        assert wf.required_fields == []
        assert wf.validation_rules == {}
        assert wf.exception_instructions == {}

    def test_to_dict_is_json_serializable(self, workflow_def: WorkflowDefinition) -> None:
        data = workflow_def.to_dict()
        roundtrip = json.loads(json.dumps(data))
        assert roundtrip["name"] == "Verify Customer Data"
        assert "raw_markdown" in roundtrip

    def test_unknown_sections_ignored(self) -> None:
        md = """# Workflow: Test

## Required Fields
- a

## Something Unknown
- ignored content

## Validation Rules
- a: matches `\\d+`
"""
        wf = parse_markdown(md)
        assert wf.required_fields == ["a"]
        assert wf.validation_rules == {"a": "matches `\\d+`"}


# --- resolve() tests ---


class TestResolve:
    def test_satisfied_when_all_fields_present_and_valid(
        self, workflow_def: WorkflowDefinition
    ) -> None:
        ctx = WorkflowContext(
            fields={"legal_name": "Patel Ophthalmology", "tax_id": "12-3456789", "dea": "AB1234567"}
        )
        result = resolve(ctx, workflow_def)
        assert result.satisfied is True
        assert result.exceptions == []

    def test_reports_missing_required_field(self, workflow_def: WorkflowDefinition) -> None:
        ctx = WorkflowContext(fields={"tax_id": "12-3456789", "dea": "AB1234567"})
        result = resolve(ctx, workflow_def)
        assert result.satisfied is False
        assert any(
            e.exception_type == "missing_required_field" and e.field == "legal_name"
            for e in result.exceptions
        )

    def test_reports_empty_string_as_missing(self, workflow_def: WorkflowDefinition) -> None:
        ctx = WorkflowContext(fields={"legal_name": "", "tax_id": "12-3456789", "dea": "AB1234567"})
        result = resolve(ctx, workflow_def)
        assert result.satisfied is False
        assert result.exceptions[0].field == "legal_name"

    def test_reports_whitespace_only_as_missing(self, workflow_def: WorkflowDefinition) -> None:
        ctx = WorkflowContext(
            fields={"legal_name": "   ", "tax_id": "12-3456789", "dea": "AB1234567"}
        )
        result = resolve(ctx, workflow_def)
        assert result.satisfied is False
        assert result.exceptions[0].field == "legal_name"

    def test_reports_invalid_format(self, workflow_def: WorkflowDefinition) -> None:
        ctx = WorkflowContext(
            fields={"legal_name": "Patel", "tax_id": "not-a-tax-id", "dea": "AB1234567"}
        )
        result = resolve(ctx, workflow_def)
        invalid = [e for e in result.exceptions if e.exception_type == "invalid_format"]
        assert len(invalid) == 1
        assert invalid[0].field == "tax_id"

    def test_user_message_does_not_leak_regex(self, workflow_def: WorkflowDefinition) -> None:
        """invalid_format detail keeps the pattern; user_message must not."""
        ctx = WorkflowContext(
            fields={"legal_name": "Patel", "tax_id": "not-a-tax-id", "dea": "AB1234567"}
        )
        result = resolve(ctx, workflow_def)
        invalid = next(e for e in result.exceptions if e.exception_type == "invalid_format")
        assert "\\d{2}-\\d{7}" in invalid.detail  # pattern visible for logs/Claude
        assert "\\d" not in invalid.user_message  # pattern NOT visible to users
        assert invalid.user_message == "Field 'tax_id' has an invalid format."

    def test_rejects_oversized_value_before_regex(self, workflow_def: WorkflowDefinition) -> None:
        """ReDoS mitigation: values over 512 chars are rejected without regex match."""
        long_value = "A" * 1000
        ctx = WorkflowContext(
            fields={"legal_name": "Patel", "tax_id": long_value, "dea": "AB1234567"}
        )
        result = resolve(ctx, workflow_def)
        invalid = [e for e in result.exceptions if e.field == "tax_id"]
        assert len(invalid) == 1
        assert "exceeds maximum length" in invalid[0].detail

    def test_validation_skipped_when_field_missing(self, workflow_def: WorkflowDefinition) -> None:
        """Missing fields should only trigger missing_required_field, not invalid_format."""
        ctx = WorkflowContext(fields={"legal_name": "Patel"})
        result = resolve(ctx, workflow_def)
        # tax_id and dea are both missing; no invalid_format should fire for them
        assert all(e.exception_type != "invalid_format" for e in result.exceptions)

    def test_resolve_under_50ms(self, workflow_def: WorkflowDefinition) -> None:
        """Happy-path acceptance: resolve() completes in <50ms with no LLM call."""
        ctx = WorkflowContext(
            fields={"legal_name": "Patel", "tax_id": "12-3456789", "dea": "AB1234567"}
        )
        # Warmup
        resolve(ctx, workflow_def)
        # Measure a single call — spec says <50ms per call
        start = time.monotonic()
        resolve(ctx, workflow_def)
        elapsed_ms = (time.monotonic() - start) * 1000
        assert elapsed_ms < 50, f"resolve() took {elapsed_ms:.2f}ms (>50ms)"


# --- evaluate_exception() tests ---


def _mock_message(text: str = "ok") -> Message:
    return Message(
        id="msg_test",
        type="message",
        role="assistant",
        model="claude-sonnet-4-20250514",
        content=[TextBlock(type="text", text=text)],
        stop_reason="end_turn",
        stop_sequence=None,
        usage=Usage(input_tokens=100, output_tokens=20),
    )


class TestEvaluateException:
    @patch("app.workflows.runtime.call_claude")
    def test_passes_workflow_markdown_to_system_prompt(
        self, mock_call: MagicMock, workflow_def: WorkflowDefinition
    ) -> None:
        mock_call.return_value = _mock_message()

        ctx = WorkflowContext(fields={}, metadata={"archetype": "independent_pharmacy"})
        evaluate_exception(ctx, "missing_required_field", workflow_def)

        kwargs = mock_call.call_args.kwargs
        system = kwargs["system"]
        # system is a list of content blocks with cache_control on the first
        assert system[0]["cache_control"] == {"type": "ephemeral"}
        assert "Verify Customer Data" in system[0]["text"]

    @patch("app.workflows.runtime.call_claude")
    def test_context_prompt_includes_exception_and_fields(
        self, mock_call: MagicMock, workflow_def: WorkflowDefinition
    ) -> None:
        mock_call.return_value = _mock_message()

        ctx = WorkflowContext(
            fields={"legal_name": "Patel"}, metadata={"archetype": "independent_pharmacy"}
        )
        evaluate_exception(ctx, "missing_required_field", workflow_def)

        kwargs = mock_call.call_args.kwargs
        context_block = kwargs["system"][1]["text"]
        assert "missing_required_field" in context_block
        assert "Patel" in context_block
        assert "independent_pharmacy" in context_block

    @patch("app.workflows.runtime.call_claude")
    def test_context_prompt_wraps_user_data_in_xml_delimiters(
        self, mock_call: MagicMock, workflow_def: WorkflowDefinition
    ) -> None:
        """Prompt-injection mitigation: fields/metadata must be XML-wrapped."""
        mock_call.return_value = _mock_message()

        ctx = WorkflowContext(
            fields={"legal_name": "Patel"},
            metadata={"archetype": "independent_pharmacy"},
        )
        evaluate_exception(ctx, "missing_required_field", workflow_def)

        context_block = mock_call.call_args.kwargs["system"][1]["text"]
        assert "<runtime_fields>" in context_block
        assert "</runtime_fields>" in context_block
        assert "<runtime_metadata>" in context_block
        assert "</runtime_metadata>" in context_block
        # Sanity: the values are inside the wrappers, not outside
        fields_section = context_block.split("<runtime_fields>")[1].split("</runtime_fields>")[0]
        assert "Patel" in fields_section

    @patch("app.workflows.runtime.call_claude")
    def test_uses_default_tools_when_not_provided(
        self, mock_call: MagicMock, workflow_def: WorkflowDefinition
    ) -> None:
        mock_call.return_value = _mock_message()

        evaluate_exception(WorkflowContext(), "missing_required_field", workflow_def)

        tools = mock_call.call_args.kwargs["tools"]
        tool_names = [t["name"] for t in tools]
        assert "suggest_next_steps" in tool_names
        assert "request_clarification" in tool_names

    @patch("app.workflows.runtime.call_claude")
    def test_accepts_tool_override(
        self, mock_call: MagicMock, workflow_def: WorkflowDefinition
    ) -> None:
        mock_call.return_value = _mock_message()
        custom_tool = {"name": "custom", "description": "x", "input_schema": {}}

        evaluate_exception(
            WorkflowContext(), "missing_required_field", workflow_def, tools=[custom_tool]
        )

        tools = mock_call.call_args.kwargs["tools"]
        assert len(tools) == 1
        assert tools[0]["name"] == "custom"

    @patch("app.workflows.runtime.call_claude")
    def test_unknown_exception_raises(
        self, mock_call: MagicMock, workflow_def: WorkflowDefinition
    ) -> None:
        with pytest.raises(KeyError, match="not defined"):
            evaluate_exception(WorkflowContext(), "totally_unknown", workflow_def)

        mock_call.assert_not_called()


# --- evaluate_exception_via_loop() tests ---


def _mock_tool_use_message() -> Message:
    """Stand-in for Claude's terminal tool-use response. Mirrors the
    `suggest_next_steps` shape the verify_customer_data flow expects."""
    from anthropic.types import ToolUseBlock

    return Message(
        id="msg_loop",
        type="message",
        role="assistant",
        model="claude-sonnet-4-20250514",
        content=[
            ToolUseBlock(
                type="tool_use",
                id="tool_use_1",
                name="suggest_next_steps",
                input={
                    "summary": "Customer is missing DEA registration.",
                    "steps": ["Obtain DEA Form 224", "Submit to local field office"],
                    "can_defer": False,
                },
            )
        ],
        stop_reason="tool_use",
        stop_sequence=None,
        usage=Usage(input_tokens=120, output_tokens=40),
    )


class TestEvaluateExceptionViaLoop:
    @patch("app.llm.loop.call_claude")
    def test_returns_message_with_tool_use_block(
        self, mock_call: MagicMock, workflow_def: WorkflowDefinition
    ) -> None:
        # The terminal-tool early-stop path: response carries the tool_use
        # block; caller (route helper) extracts it without the loop's tool
        # handler ever firing.
        mock_call.return_value = _mock_tool_use_message()

        ctx = WorkflowContext(
            fields={"legal_name": "Patel"}, metadata={"archetype": "independent_pharmacy"}
        )
        result = evaluate_exception_via_loop(ctx, "missing_required_field", workflow_def)

        assert result.stop_reason == "tool_use"
        assert mock_call.call_count == 1  # exactly one iteration

    @patch("app.llm.loop.call_claude")
    def test_unreachable_handler_is_not_invoked(
        self, mock_call: MagicMock, workflow_def: WorkflowDefinition
    ) -> None:
        # If the early-stop predicate ever regressed and tool_handler ran,
        # _unreachable_tool_handler raises AssertionError. This test pins
        # the contract: a tool_use response must NOT trigger handler
        # execution under the current loop wiring.
        mock_call.return_value = _mock_tool_use_message()

        evaluate_exception_via_loop(WorkflowContext(), "missing_required_field", workflow_def)
        # Implicit: no AssertionError raised. Pin explicit by asserting
        # the call count stayed at 1 — handler invocation would have
        # appended a tool_result and triggered iteration 2 (capped at
        # max_iterations=1 → for-else warning, but call_count stays 1).
        assert mock_call.call_count == 1

    @patch("app.llm.loop.call_claude")
    def test_prompt_shape_matches_evaluate_exception(
        self, mock_call: MagicMock, workflow_def: WorkflowDefinition
    ) -> None:
        # Parity check: the loop variant must shape the system prompt
        # identically to the direct variant (same _build_*_prompt helpers).
        mock_call.return_value = _mock_tool_use_message()

        ctx = WorkflowContext(
            fields={"legal_name": "Patel"}, metadata={"archetype": "independent_pharmacy"}
        )
        evaluate_exception_via_loop(ctx, "missing_required_field", workflow_def)

        kwargs = mock_call.call_args.kwargs
        system = kwargs["system"]
        assert system[0]["cache_control"] == {"type": "ephemeral"}
        assert "Verify Customer Data" in system[0]["text"]
        context_block = system[1]["text"]
        assert "missing_required_field" in context_block
        assert "Patel" in context_block
        assert "<runtime_fields>" in context_block

    @patch("app.llm.loop.call_claude")
    def test_uses_default_workflow_tools_when_not_provided(
        self, mock_call: MagicMock, workflow_def: WorkflowDefinition
    ) -> None:
        mock_call.return_value = _mock_tool_use_message()

        evaluate_exception_via_loop(WorkflowContext(), "missing_required_field", workflow_def)

        tools = mock_call.call_args.kwargs["tools"]
        names = [t["name"] for t in tools]
        assert set(names) == {"suggest_next_steps", "request_clarification"}

    @patch("app.llm.loop.call_claude")
    def test_unknown_exception_raises(
        self, mock_call: MagicMock, workflow_def: WorkflowDefinition
    ) -> None:
        with pytest.raises(KeyError, match="not defined"):
            evaluate_exception_via_loop(WorkflowContext(), "totally_unknown", workflow_def)

        mock_call.assert_not_called()


# --- workflow_tools tests ---


class TestWorkflowTools:
    def test_suggest_next_steps_shape(self) -> None:
        tool = suggest_next_steps_tool()
        assert tool["name"] == "suggest_next_steps"
        required = tool["input_schema"]["required"]
        assert set(required) == {"summary", "steps", "can_defer"}

    def test_request_clarification_shape(self) -> None:
        tool = request_clarification_tool()
        assert tool["name"] == "request_clarification"
        assert "field" in tool["input_schema"]["required"]
        assert "question" in tool["input_schema"]["required"]

    def test_default_workflow_tools_returns_both(self) -> None:
        tools = default_workflow_tools()
        names = [t["name"] for t in tools]
        assert set(names) == {"suggest_next_steps", "request_clarification"}
