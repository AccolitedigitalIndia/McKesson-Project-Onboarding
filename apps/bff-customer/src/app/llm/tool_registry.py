"""Tool registry for dispatching tool_use blocks by name.

When Claude returns one or more tool_use blocks, run_loop iterates them
and calls this registry's handle() to dispatch each by name. Parallel
tool execution falls out for free — the loop executes every ToolUseBlock
in a response before sending results back.

Note: this is not the Anthropic "Batch Tool" pattern (a wrapper tool
that lets Claude request many calls in one tool_use block to save
output tokens). Deferred to H1 if profiling shows it's worthwhile.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.logging import get_logger

log = get_logger(__name__)

ToolFunction = Callable[[dict[str, Any]], Any]


class ToolRegistry:
    """Registry of named tool handlers dispatched by tool_use name.

    Usage:
        registry = ToolRegistry()
        registry.register("lookup_customer", lookup_customer_fn)
        registry.register("check_compliance", check_compliance_fn)

        # Use as the tool_handler for run_loop:
        result = run_loop(
            ...,
            tool_handler=registry.handle,
        )
    """

    def __init__(self) -> None:
        self._tools: dict[str, ToolFunction] = {}

    def register(self, name: str, handler: ToolFunction) -> None:
        """Register a tool handler by name."""
        self._tools[name] = handler

    def handle(self, name: str, input_data: dict[str, Any]) -> Any:
        """Execute a tool by name. Used as the tool_handler for run_loop.

        Args:
            name: The tool name from Claude's tool_use block.
            input_data: The input parameters from Claude.

        Returns:
            The tool's result.

        Raises:
            ValueError: If the tool name is not registered.
        """
        handler = self._tools.get(name)
        if handler is None:
            # Log the registered-names inventory server-side only — the
            # ValueError message propagates to Claude via is_error tool
            # results, and we don't want to leak capabilities there.
            log.warning(
                "unknown_tool_requested",
                tool_name=name,
                registered=list(self._tools.keys()),
            )
            raise ValueError(f"Unknown tool: {name}")

        log.info("tool_execute", tool_name=name)
        return handler(input_data)

    @property
    def names(self) -> list[str]:
        """List registered tool names."""
        return list(self._tools.keys())
