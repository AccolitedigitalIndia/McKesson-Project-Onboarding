"""LLM utilities: Claude client, prompt builders, and structured-output helpers."""

from app.llm.client import (
    ALLOWED_MODELS,
    DEFAULT_MODEL,
    MAX_TOKENS_CEILING,
    MODEL_HAIKU,
    MODEL_SONNET,
    call_claude,
    get_client,
    reset_client,
)
from app.llm.loop import (
    DEFAULT_MAX_ITERATIONS,
    MAX_PARALLEL_TOOL_CALLS,
    MAX_TOOL_RESULT_BYTES,
    LoopResult,
    ToolHandler,
    run_loop,
)
from app.llm.prompts import system_prompt, system_prompt_with_context
from app.llm.tool_registry import ToolFunction, ToolRegistry
from app.llm.tools import (
    define_tool,
    extract_json,
    extract_text,
    extract_tool_calls,
    format_tool_result,
)

__all__ = [
    "ALLOWED_MODELS",
    "DEFAULT_MAX_ITERATIONS",
    "DEFAULT_MODEL",
    "MAX_PARALLEL_TOOL_CALLS",
    "MAX_TOKENS_CEILING",
    "MAX_TOOL_RESULT_BYTES",
    "MODEL_HAIKU",
    "MODEL_SONNET",
    "LoopResult",
    "ToolFunction",
    "ToolHandler",
    "ToolRegistry",
    "call_claude",
    "define_tool",
    "extract_json",
    "extract_text",
    "extract_tool_calls",
    "format_tool_result",
    "get_client",
    "reset_client",
    "run_loop",
    "system_prompt",
    "system_prompt_with_context",
]
