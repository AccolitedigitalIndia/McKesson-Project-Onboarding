"""Structured output extraction and tool definition helpers.

Provides utilities to extract text and tool use blocks from Claude
responses, and helpers to define tools for the agentic loop (L1.2).
"""

from __future__ import annotations

import json
from typing import Any

from anthropic.types import Message, TextBlock, ToolUseBlock


def extract_text(response: Message) -> str:
    """Extract concatenated text from all TextBlock content blocks.

    Args:
        response: An Anthropic Message response.

    Returns:
        The concatenated text content. Empty string if no text blocks.
    """
    parts = []
    for block in response.content:
        if isinstance(block, TextBlock):
            parts.append(block.text)
    return "\n".join(parts)


def extract_tool_calls(response: Message) -> list[ToolUseBlock]:
    """Extract all tool use blocks from a response.

    Args:
        response: An Anthropic Message response.

    Returns:
        List of ToolUseBlock instances. Empty list if no tool calls.
    """
    return [block for block in response.content if isinstance(block, ToolUseBlock)]


def extract_json(response: Message) -> Any:
    """Extract and parse JSON from the first text block.

    Useful when Claude is instructed to respond with JSON only.
    Strips markdown code fences if present. Uses only the first TextBlock —
    concatenating multiple blocks would almost certainly yield invalid JSON.

    Security: no size or depth bound is applied to the parsed value. Callers
    MUST validate the result against a Pydantic model (or equivalent) before
    using it — both for type safety and to bound memory from pathological
    responses.

    Args:
        response: An Anthropic Message response.

    Returns:
        Parsed JSON value.

    Raises:
        ValueError: If no text content or invalid JSON.
    """
    text = ""
    for block in response.content:
        if isinstance(block, TextBlock):
            text = block.text.strip()
            break
    if not text:
        raise ValueError("No text content in response")

    # Strip outer markdown code fences if Claude wraps the JSON
    if text.startswith("```"):
        lines = text.split("\n")
        lines = lines[1:]  # remove opening fence (```json or ```)
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]  # remove closing fence
        text = "\n".join(lines).strip()

    return json.loads(text)


def define_tool(
    name: str,
    description: str,
    input_schema: dict[str, Any],
    *,
    cache: bool = False,
) -> dict[str, Any]:
    """Build a tool definition for the Claude API.

    Args:
        name: Tool name (snake_case, descriptive).
        description: What the tool does — Claude reads this to decide
            when to use it.
        input_schema: JSON Schema for the tool's input parameters.
        cache: Whether to add cache_control for prompt caching.
            Use when the tool schema is large and reused across calls.

    Returns:
        A tool definition dict for call_claude()'s tools parameter.
    """
    tool: dict[str, Any] = {
        "name": name,
        "description": description,
        "input_schema": input_schema,
    }
    if cache:
        tool["cache_control"] = {"type": "ephemeral"}
    return tool


def format_tool_result(
    tool_use_id: str,
    content: Any,
    *,
    is_error: bool = False,
) -> dict[str, Any]:
    """Format a tool result for sending back to Claude.

    Args:
        tool_use_id: The tool_use_id from the ToolUseBlock.
        content: The result content (will be JSON-serialized if not a string).
        is_error: Whether this result represents an error.

    Returns:
        A tool result message content block.

    Raises:
        TypeError: If `content` is not a string and not JSON-serializable
            (e.g. a Pydantic model, datetime, or custom object). Convert to
            a dict via `.model_dump()` or similar before calling.
    """
    if isinstance(content, str):
        result_content = content
    else:
        result_content = json.dumps(content)

    return {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": result_content,
        "is_error": is_error,
    }
