"""Reusable agentic loop for multi-turn Claude tool use.

Pattern: request → check stop_reason == "tool_use" → execute tool(s) →
inspect results → repeat until completion or max iterations.

Each iteration logs telemetry (iteration count, tool calls, token usage).

NOTE: run_loop() is synchronous and call_claude() blocks. When wiring this
into FastAPI (L1.3), do not call directly from an async handler — it will
block the event loop.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from anthropic.types import Message, ToolUseBlock
from app.llm.client import call_claude
from app.llm.tools import extract_tool_calls, format_tool_result
from app.logging import get_logger

log = get_logger(__name__)

# Type alias for a tool handler: takes tool name and input dict, returns result.
#
# Authorization contract: tool inputs originate from Claude, which in turn
# derives them from user content — treat them as untrusted. Handlers MUST
# authorize against the current AuthContext before acting on IDs/paths,
# the same way any other user-scoped endpoint would.
ToolHandler = Callable[[str, dict[str, Any]], Any]

DEFAULT_MAX_ITERATIONS = 10

# Bounds on tool-result payloads returned to Claude. The loop is an API
# boundary — Claude is an external service and tool inputs flow from user
# content — so we cap size and fan-out here rather than trusting handlers.
MAX_TOOL_RESULT_BYTES = 10_000
MAX_PARALLEL_TOOL_CALLS = 20


@dataclass
class LoopResult:
    """Result of an agentic loop execution.

    Attributes:
        response: The final Anthropic Message (last one returned from the API).
        iterations: Number of loop iterations executed.
        total_tool_calls: Total tool invocations across all iterations.
        total_input_tokens: Sum of input_tokens across all iterations.
        total_output_tokens: Sum of output_tokens across all iterations.
        history: Full conversation — a copy of the caller's initial messages
            plus every assistant response and tool_result message appended
            during the loop. Suitable for resuming a conversation.

            Warning: `history` carries full tool inputs and outputs, which
            may include customer PII, credentials pulled by a tool, or
            anything else a handler returned. Do not serialize it into
            HTTP responses or info-level logs; keep it server-side.
    """

    response: Message
    iterations: int
    total_tool_calls: int
    total_input_tokens: int
    total_output_tokens: int
    history: list[dict[str, Any]] = field(default_factory=list)


def run_loop(
    *,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    tool_handler: ToolHandler,
    system: str | list[dict[str, Any]] | None = None,
    model: str | None = None,
    max_tokens: int = 4096,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
    should_continue: Callable[[Message, int], bool] | None = None,
    result_inspector: Callable[[list[dict[str, Any]]], bool] | None = None,
) -> LoopResult:
    """Run an agentic loop until Claude stops requesting tools.

    Args:
        messages: Initial conversation messages.
        tools: Tool definitions for call_claude().
        tool_handler: Function that executes a tool given (name, input).
            Should return the result content, or raise an exception
            which will be sent back as an is_error tool result.

            Authorization: tool inputs come from Claude, which derives them
            from user content. Handlers MUST authorize against the current
            AuthContext before acting on IDs, paths, or other references —
            the loop itself does not authorize.
        system: System prompt (string or cached content blocks).
        model: Model override (defaults to call_claude's default).
        max_tokens: Max tokens per response.
        max_iterations: Safety guard — loop stops after this many iterations.
        should_continue: Optional callback to decide whether to continue
            after each iteration. Receives (response, iteration_count).
            Return False to stop early. Defaults to continuing while
            stop_reason == "tool_use".

            NOTE: Early termination is an escape hatch (timeout, budget,
            user cancellation) — it abandons the conversation. If it fires
            on a stop_reason == "tool_use" response, pending tool calls
            are not executed and LoopResult.history contains unresolved
            tool_use blocks that the Anthropic API will reject if the
            conversation is continued. Callers who need clean termination
            should inspect stop_reason themselves before resuming.
        result_inspector: Optional callback for environment inspection
            after each tool batch. Receives the formatted tool result
            blocks. Return False to abort the loop (results are still
            appended to history so the conversation remains valid).

    Returns:
        LoopResult with the final response and telemetry.
    """
    if max_iterations < 1:
        raise ValueError("max_iterations must be >= 1")

    messages = list(messages)  # don't mutate caller's list
    total_input_tokens = 0
    total_output_tokens = 0
    total_tool_calls = 0

    call_kwargs: dict[str, Any] = {
        "tools": tools,
        "max_tokens": max_tokens,
    }
    if system is not None:
        call_kwargs["system"] = system
    if model is not None:
        call_kwargs["model"] = model

    for iteration in range(1, max_iterations + 1):
        response = call_claude(messages=messages, **call_kwargs)

        total_input_tokens += response.usage.input_tokens
        total_output_tokens += response.usage.output_tokens

        # Append assistant response to history
        messages.append({"role": "assistant", "content": response.content})

        # Check if we should continue
        if should_continue is not None:
            if not should_continue(response, iteration):
                log.info(
                    "agentic_loop_early_stop",
                    iteration=iteration,
                    stop_reason=response.stop_reason,
                )
                break

        if response.stop_reason != "tool_use":
            break

        # Execute all tool calls in this response
        tool_calls = extract_tool_calls(response)
        if not tool_calls:
            log.warning(
                "agentic_loop_tool_use_without_tool_calls",
                iteration=iteration,
            )
            break
        tool_results = _execute_tools(tool_calls, tool_handler)
        tool_calls_requested = len(tool_calls)
        tool_calls_executed = min(tool_calls_requested, MAX_PARALLEL_TOOL_CALLS)
        tool_calls_capped = tool_calls_requested - tool_calls_executed
        total_tool_calls += tool_calls_requested

        log.info(
            "agentic_loop_iteration",
            iteration=iteration,
            tool_calls_requested=tool_calls_requested,
            tool_calls_executed=tool_calls_executed,
            tool_calls_capped=tool_calls_capped,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )

        messages.append({"role": "user", "content": tool_results})

        # Environment inspection — caller can abort after seeing results
        if result_inspector is not None and not result_inspector(tool_results):
            log.info(
                "agentic_loop_result_inspector_abort",
                iteration=iteration,
            )
            break
    else:
        log.warning(
            "agentic_loop_max_iterations",
            max_iterations=max_iterations,
            total_tool_calls=total_tool_calls,
        )

    log.info(
        "agentic_loop_complete",
        iterations=iteration,
        total_tool_calls=total_tool_calls,
        total_input_tokens=total_input_tokens,
        total_output_tokens=total_output_tokens,
        stop_reason=response.stop_reason,
    )

    return LoopResult(
        response=response,
        iterations=iteration,
        total_tool_calls=total_tool_calls,
        total_input_tokens=total_input_tokens,
        total_output_tokens=total_output_tokens,
        history=messages,
    )


def _execute_tools(
    tool_calls: list[ToolUseBlock],
    handler: ToolHandler,
) -> list[dict[str, Any]]:
    """Execute tool calls and return formatted results.

    Each tool is executed via the handler. Exceptions are caught and
    returned as is_error results so the loop can continue.
    """
    results: list[dict[str, Any]] = []

    # Cap parallel tool calls per iteration. Every tool_use block must get
    # a matching tool_result, so excess calls are answered with is_error
    # rather than dropped silently. Anthropic matches by tool_use_id (not
    # position), so appending the excess results ahead of the executed
    # ones is safe — the ordering is intentional.
    if len(tool_calls) > MAX_PARALLEL_TOOL_CALLS:
        log.warning(
            "parallel_tool_calls_exceeded_cap",
            requested=len(tool_calls),
            cap=MAX_PARALLEL_TOOL_CALLS,
        )
        excess = tool_calls[MAX_PARALLEL_TOOL_CALLS:]
        tool_calls = tool_calls[:MAX_PARALLEL_TOOL_CALLS]
        for dropped in excess:
            results.append(
                format_tool_result(
                    dropped.id,
                    "Tool call dropped: parallel-call cap exceeded.",
                    is_error=True,
                )
            )

    for tool_call in tool_calls:
        # Anthropic SDK types input as object; in practice it's always a dict.
        if isinstance(tool_call.input, dict):
            input_data = tool_call.input
        else:
            log.warning(
                "tool_input_unexpected_type",
                tool_name=tool_call.name,
                input_type=type(tool_call.input).__name__,
            )
            input_data = {}
        try:
            result = handler(tool_call.name, input_data)
            formatted = format_tool_result(tool_call.id, result)
        except Exception as e:
            # Log full exception server-side; return a generic message to
            # Claude. Raw exception strings can echo attacker-influenced
            # content once tools reach external sources.
            log.warning(
                "tool_execution_error",
                tool_name=tool_call.name,
                error=str(e),
            )
            formatted = format_tool_result(tool_call.id, "Tool execution failed.", is_error=True)
        results.append(_truncate_result_content(formatted, tool_call.name))
    return results


def _truncate_result_content(formatted: dict[str, Any], tool_name: str) -> dict[str, Any]:
    """Cap the stringified content so huge tool outputs can't balloon the
    next Claude request (and the token cost with it)."""
    content = formatted["content"]
    if not isinstance(content, str):
        return formatted
    encoded = content.encode("utf-8")
    if len(encoded) <= MAX_TOOL_RESULT_BYTES:
        return formatted
    log.warning(
        "tool_result_truncated",
        tool_name=tool_name,
        original_bytes=len(encoded),
        cap=MAX_TOOL_RESULT_BYTES,
    )
    # errors="replace" keeps a partial multi-byte character visible as �
    # instead of silently dropping up to 3 bytes at the cut point.
    truncated = encoded[:MAX_TOOL_RESULT_BYTES].decode("utf-8", errors="replace")
    formatted["content"] = truncated + "\n... [truncated]"
    return formatted
