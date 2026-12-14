"""Tests for L1.2 agentic loop and tool registry dispatch.

Uses a mock Anthropic client — no real API calls.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from anthropic.types import (
    ContentBlock,
    Message,
    TextBlock,
    ToolUseBlock,
    Usage,
)
from app.llm.loop import (
    MAX_PARALLEL_TOOL_CALLS,
    MAX_TOOL_RESULT_BYTES,
    run_loop,
)
from app.llm.tool_registry import ToolRegistry
from app.llm.tools import extract_text, format_tool_result

# --- Fixtures ---


def _make_message(
    content: list[ContentBlock],
    stop_reason: str = "end_turn",
    input_tokens: int = 100,
    output_tokens: int = 50,
) -> Message:
    """Build a mock Anthropic Message."""
    return Message(
        id="msg_test",
        type="message",
        role="assistant",
        model="claude-sonnet-4-20250514",
        content=content,
        stop_reason=stop_reason,
        stop_sequence=None,
        usage=Usage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        ),
    )


def _tool_use_block(
    tool_id: str,
    name: str,
    input_data: dict[str, Any],
) -> ToolUseBlock:
    return ToolUseBlock(
        type="tool_use",
        id=tool_id,
        name=name,
        input=input_data,
    )


TOOLS = [
    {
        "name": "lookup_customer",
        "description": "Look up a customer by ID.",
        "input_schema": {
            "type": "object",
            "properties": {"customer_id": {"type": "string"}},
            "required": ["customer_id"],
        },
    },
    {
        "name": "check_compliance",
        "description": "Check compliance status.",
        "input_schema": {
            "type": "object",
            "properties": {"customer_id": {"type": "string"}},
            "required": ["customer_id"],
        },
    },
]


@pytest.fixture()
def registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(
        "lookup_customer",
        lambda data: {"name": "Dr. Patel", "status": "active"},
    )
    reg.register(
        "check_compliance",
        lambda data: {"dea_valid": True, "npi_valid": True},
    )
    return reg


# --- ToolRegistry tests ---


class TestToolRegistry:
    def test_register_and_handle(self, registry: ToolRegistry) -> None:
        result = registry.handle("lookup_customer", {"customer_id": "C1"})
        assert result == {"name": "Dr. Patel", "status": "active"}

    def test_unknown_tool_raises(self, registry: ToolRegistry) -> None:
        with pytest.raises(ValueError, match="Unknown tool: bogus") as exc_info:
            registry.handle("bogus", {})
        # The raised message must not leak the registered-tool inventory —
        # it propagates to Claude via is_error tool results.
        assert "lookup_customer" not in str(exc_info.value)
        assert "check_compliance" not in str(exc_info.value)

    def test_names(self, registry: ToolRegistry) -> None:
        assert set(registry.names) == {"lookup_customer", "check_compliance"}

    def test_handler_exception_propagates(self) -> None:
        def boom(data: dict[str, Any]) -> Any:
            raise RuntimeError("kaboom")

        reg = ToolRegistry()
        reg.register("boom", boom)
        with pytest.raises(RuntimeError, match="kaboom"):
            reg.handle("boom", {})


# --- Agentic loop tests ---


class TestRunLoop:
    def test_rejects_zero_max_iterations(self, registry: ToolRegistry) -> None:
        with pytest.raises(ValueError, match="max_iterations must be >= 1"):
            run_loop(
                messages=[{"role": "user", "content": "Hi"}],
                tools=TOOLS,
                tool_handler=registry.handle,
                max_iterations=0,
            )

    def test_rejects_negative_max_iterations(self, registry: ToolRegistry) -> None:
        with pytest.raises(ValueError, match="max_iterations must be >= 1"):
            run_loop(
                messages=[{"role": "user", "content": "Hi"}],
                tools=TOOLS,
                tool_handler=registry.handle,
                max_iterations=-1,
            )

    @patch("app.llm.loop.call_claude")
    def test_single_turn_no_tools(self, mock_call: MagicMock, registry: ToolRegistry) -> None:
        """When Claude responds without tool use, loop completes in 1 iteration."""
        mock_call.return_value = _make_message(
            content=[TextBlock(type="text", text="Hello, no tools needed.")],
            stop_reason="end_turn",
        )

        result = run_loop(
            messages=[{"role": "user", "content": "Hi"}],
            tools=TOOLS,
            tool_handler=registry.handle,
        )

        assert result.iterations == 1
        assert result.total_tool_calls == 0
        assert result.response.stop_reason == "end_turn"
        assert extract_text(result.response) == "Hello, no tools needed."

    @patch("app.llm.loop.call_claude")
    def test_two_tools_in_sequence(self, mock_call: MagicMock, registry: ToolRegistry) -> None:
        """Loop executes two tools across two iterations then completes."""
        mock_call.side_effect = [
            # Iteration 1: Claude requests lookup_customer
            _make_message(
                content=[
                    _tool_use_block("tu_1", "lookup_customer", {"customer_id": "C1"}),
                ],
                stop_reason="tool_use",
            ),
            # Iteration 2: Claude requests check_compliance
            _make_message(
                content=[
                    _tool_use_block("tu_2", "check_compliance", {"customer_id": "C1"}),
                ],
                stop_reason="tool_use",
            ),
            # Iteration 3: Claude summarizes
            _make_message(
                content=[TextBlock(type="text", text="Customer is compliant.")],
                stop_reason="end_turn",
            ),
        ]

        result = run_loop(
            messages=[{"role": "user", "content": "Check customer C1"}],
            tools=TOOLS,
            tool_handler=registry.handle,
        )

        assert result.iterations == 3
        assert result.total_tool_calls == 2
        assert result.response.stop_reason == "end_turn"

    @patch("app.llm.loop.call_claude")
    def test_parallel_tool_calls(self, mock_call: MagicMock, registry: ToolRegistry) -> None:
        """Loop handles multiple tool calls in a single response."""
        mock_call.side_effect = [
            # Iteration 1: Claude requests both tools at once
            _make_message(
                content=[
                    _tool_use_block("tu_1", "lookup_customer", {"customer_id": "C1"}),
                    _tool_use_block("tu_2", "check_compliance", {"customer_id": "C1"}),
                ],
                stop_reason="tool_use",
            ),
            # Iteration 2: Claude summarizes
            _make_message(
                content=[TextBlock(type="text", text="Both checks done.")],
                stop_reason="end_turn",
            ),
        ]

        result = run_loop(
            messages=[{"role": "user", "content": "Check customer C1"}],
            tools=TOOLS,
            tool_handler=registry.handle,
        )

        assert result.iterations == 2
        assert result.total_tool_calls == 2

    @patch("app.llm.loop.call_claude")
    def test_tool_error_is_handled(self, mock_call: MagicMock) -> None:
        """When a tool handler raises, the error is sent back and the loop continues."""

        def failing_handler(name: str, data: dict[str, Any]) -> Any:
            if name == "lookup_customer":
                raise RuntimeError("Database connection failed")
            return {"ok": True}

        mock_call.side_effect = [
            # Iteration 1: Claude requests the failing tool
            _make_message(
                content=[
                    _tool_use_block("tu_1", "lookup_customer", {"customer_id": "C1"}),
                ],
                stop_reason="tool_use",
            ),
            # Iteration 2: Claude handles the error gracefully
            _make_message(
                content=[
                    TextBlock(type="text", text="I encountered an error looking up the customer.")
                ],
                stop_reason="end_turn",
            ),
        ]

        result = run_loop(
            messages=[{"role": "user", "content": "Check customer C1"}],
            tools=TOOLS,
            tool_handler=failing_handler,
        )

        assert result.iterations == 2
        assert result.total_tool_calls == 1
        # The error was sent back as a generic is_error tool result —
        # the raw exception string is intentionally not echoed to Claude.
        tool_result_msg = result.history[2]  # user message with tool results
        assert tool_result_msg["role"] == "user"
        assert tool_result_msg["content"][0]["is_error"] is True
        assert tool_result_msg["content"][0]["content"] == "Tool execution failed."

    @patch("app.llm.loop.call_claude")
    def test_max_iterations_guard(self, mock_call: MagicMock, registry: ToolRegistry) -> None:
        """Loop stops after max_iterations even if Claude keeps requesting tools."""
        mock_call.return_value = _make_message(
            content=[
                _tool_use_block("tu_1", "lookup_customer", {"customer_id": "C1"}),
            ],
            stop_reason="tool_use",
        )

        result = run_loop(
            messages=[{"role": "user", "content": "Loop forever"}],
            tools=TOOLS,
            tool_handler=registry.handle,
            max_iterations=3,
        )

        assert result.iterations == 3
        assert result.total_tool_calls == 3
        assert result.response.stop_reason == "tool_use"  # never got to end_turn

    @patch("app.llm.loop.call_claude")
    def test_token_accounting(self, mock_call: MagicMock, registry: ToolRegistry) -> None:
        """Total tokens are accumulated across iterations."""
        mock_call.side_effect = [
            _make_message(
                content=[
                    _tool_use_block("tu_1", "lookup_customer", {"customer_id": "C1"}),
                ],
                stop_reason="tool_use",
                input_tokens=200,
                output_tokens=50,
            ),
            _make_message(
                content=[TextBlock(type="text", text="Done.")],
                stop_reason="end_turn",
                input_tokens=300,
                output_tokens=75,
            ),
        ]

        result = run_loop(
            messages=[{"role": "user", "content": "Check C1"}],
            tools=TOOLS,
            tool_handler=registry.handle,
        )

        assert result.total_input_tokens == 500
        assert result.total_output_tokens == 125

    @patch("app.llm.loop.call_claude")
    def test_should_continue_callback(self, mock_call: MagicMock, registry: ToolRegistry) -> None:
        """Custom should_continue callback can stop the loop early."""
        mock_call.side_effect = [
            _make_message(
                content=[
                    _tool_use_block("tu_1", "lookup_customer", {"customer_id": "C1"}),
                ],
                stop_reason="tool_use",
            ),
            _make_message(
                content=[TextBlock(type="text", text="More work...")],
                stop_reason="end_turn",
            ),
        ]

        result = run_loop(
            messages=[{"role": "user", "content": "Check C1"}],
            tools=TOOLS,
            tool_handler=registry.handle,
            should_continue=lambda resp, i: i < 1,  # stop after first iteration
        )

        assert result.iterations == 1

    @patch("app.llm.loop.call_claude")
    def test_result_inspector_aborts(self, mock_call: MagicMock, registry: ToolRegistry) -> None:
        """result_inspector returning False aborts the loop after tools run."""
        mock_call.side_effect = [
            _make_message(
                content=[
                    _tool_use_block("tu_1", "lookup_customer", {"customer_id": "C1"}),
                ],
                stop_reason="tool_use",
            ),
            # Second call should never happen — inspector aborts first
            _make_message(
                content=[TextBlock(type="text", text="Should not reach")],
                stop_reason="end_turn",
            ),
        ]

        inspected: list[list[dict[str, Any]]] = []

        def inspector(results: list[dict[str, Any]]) -> bool:
            inspected.append(results)
            return False  # abort

        result = run_loop(
            messages=[{"role": "user", "content": "Check C1"}],
            tools=TOOLS,
            tool_handler=registry.handle,
            result_inspector=inspector,
        )

        assert result.iterations == 1
        assert result.total_tool_calls == 1
        assert len(inspected) == 1  # inspector was called once
        assert mock_call.call_count == 1  # second API call never made

    @patch("app.llm.loop.call_claude")
    def test_result_inspector_continues(self, mock_call: MagicMock, registry: ToolRegistry) -> None:
        """result_inspector returning True lets the loop run to natural completion."""
        mock_call.side_effect = [
            _make_message(
                content=[
                    _tool_use_block("tu_1", "lookup_customer", {"customer_id": "C1"}),
                ],
                stop_reason="tool_use",
            ),
            _make_message(
                content=[TextBlock(type="text", text="Done.")],
                stop_reason="end_turn",
            ),
        ]

        inspected: list[list[dict[str, Any]]] = []

        def inspector(results: list[dict[str, Any]]) -> bool:
            inspected.append(results)
            return True  # continue

        result = run_loop(
            messages=[{"role": "user", "content": "Check C1"}],
            tools=TOOLS,
            tool_handler=registry.handle,
            result_inspector=inspector,
        )

        assert result.iterations == 2
        assert result.total_tool_calls == 1
        assert len(inspected) == 1
        assert result.response.stop_reason == "end_turn"
        assert mock_call.call_count == 2

    @patch("app.llm.loop.call_claude")
    def test_tool_use_stop_reason_without_tool_blocks(
        self, mock_call: MagicMock, registry: ToolRegistry
    ) -> None:
        """stop_reason='tool_use' with no ToolUseBlocks hits the defensive break."""
        mock_call.return_value = _make_message(
            content=[TextBlock(type="text", text="Thinking...")],
            stop_reason="tool_use",
        )

        result = run_loop(
            messages=[{"role": "user", "content": "Hi"}],
            tools=TOOLS,
            tool_handler=registry.handle,
        )

        assert result.iterations == 1
        assert result.total_tool_calls == 0
        assert mock_call.call_count == 1
        assert result.response.stop_reason == "tool_use"

    @patch("app.llm.loop.call_claude")
    def test_multiple_is_errors_in_batch(self, mock_call: MagicMock) -> None:
        """Every failing tool in a parallel batch comes back as is_error=True."""

        def failing_handler(name: str, data: dict[str, Any]) -> Any:
            raise RuntimeError(f"{name} failed")

        mock_call.side_effect = [
            _make_message(
                content=[
                    _tool_use_block("tu_1", "lookup_customer", {"customer_id": "C1"}),
                    _tool_use_block("tu_2", "check_compliance", {"customer_id": "C1"}),
                ],
                stop_reason="tool_use",
            ),
            _make_message(
                content=[TextBlock(type="text", text="Both failed.")],
                stop_reason="end_turn",
            ),
        ]

        result = run_loop(
            messages=[{"role": "user", "content": "Check C1"}],
            tools=TOOLS,
            tool_handler=failing_handler,
        )

        assert result.iterations == 2
        assert result.total_tool_calls == 2
        tool_result_msg = result.history[2]
        assert tool_result_msg["role"] == "user"
        results = tool_result_msg["content"]
        assert len(results) == 2
        assert all(r["is_error"] is True for r in results)
        assert all(r["content"] == "Tool execution failed." for r in results)
        assert results[0]["tool_use_id"] == "tu_1"
        assert results[1]["tool_use_id"] == "tu_2"

    @patch("app.llm.loop.call_claude")
    def test_parallel_tool_calls_exceed_cap(self, mock_call: MagicMock) -> None:
        """Tool calls beyond MAX_PARALLEL_TOOL_CALLS get is_error results;
        every tool_use still gets a matching tool_result, and the handler
        only runs for the non-excess calls."""
        over_cap = MAX_PARALLEL_TOOL_CALLS + 3
        tool_use_blocks = [
            _tool_use_block(f"tu_{i}", "lookup_customer", {"customer_id": f"C{i}"})
            for i in range(over_cap)
        ]
        mock_call.side_effect = [
            _make_message(content=tool_use_blocks, stop_reason="tool_use"),
            _make_message(
                content=[TextBlock(type="text", text="Done.")],
                stop_reason="end_turn",
            ),
        ]

        handler_calls = 0

        def counting_handler(name: str, data: dict[str, Any]) -> Any:
            nonlocal handler_calls
            handler_calls += 1
            return {"ok": True}

        result = run_loop(
            messages=[{"role": "user", "content": "Go"}],
            tools=TOOLS,
            tool_handler=counting_handler,
        )

        tool_result_msg = result.history[2]
        results = tool_result_msg["content"]
        assert len(results) == over_cap  # one tool_result per tool_use
        # Every tool_use_id appears exactly once — guards against a bug
        # that duplicates IDs (e.g., slicing the wrong end of the list).
        expected_ids = {f"tu_{i}" for i in range(over_cap)}
        assert {r["tool_use_id"] for r in results} == expected_ids
        error_results = [r for r in results if r["is_error"]]
        assert len(error_results) == 3
        assert all(
            r["content"] == "Tool call dropped: parallel-call cap exceeded." for r in error_results
        )
        # Handler actually ran only for the capped subset.
        assert handler_calls == MAX_PARALLEL_TOOL_CALLS

    @patch("app.llm.loop.call_claude")
    def test_tool_result_truncated_over_byte_cap(self, mock_call: MagicMock) -> None:
        """Tool output larger than MAX_TOOL_RESULT_BYTES is truncated with
        a marker before being sent back to Claude."""
        huge = "x" * (MAX_TOOL_RESULT_BYTES + 100)

        def big_handler(name: str, data: dict[str, Any]) -> Any:
            return huge

        mock_call.side_effect = [
            _make_message(
                content=[_tool_use_block("tu_1", "lookup_customer", {"customer_id": "C1"})],
                stop_reason="tool_use",
            ),
            _make_message(
                content=[TextBlock(type="text", text="Got it.")],
                stop_reason="end_turn",
            ),
        ]

        result = run_loop(
            messages=[{"role": "user", "content": "Go"}],
            tools=TOOLS,
            tool_handler=big_handler,
        )

        content = result.history[2]["content"][0]["content"]
        marker = "\n... [truncated]"
        assert content.endswith("... [truncated]")
        assert len(content.encode("utf-8")) <= MAX_TOOL_RESULT_BYTES + len(marker)


# --- format_tool_result tests ---


class TestFormatToolResult:
    def test_string_content(self) -> None:
        result = format_tool_result("tu_1", "success")
        assert result["tool_use_id"] == "tu_1"
        assert result["content"] == "success"
        assert result["is_error"] is False

    def test_dict_content_serialized(self) -> None:
        result = format_tool_result("tu_2", {"key": "value"})
        assert result["content"] == '{"key": "value"}'

    def test_error_flag(self) -> None:
        result = format_tool_result("tu_3", "something broke", is_error=True)
        assert result["is_error"] is True
