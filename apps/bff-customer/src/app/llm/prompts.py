"""System prompt construction with cache control markers.

Prompt caching requires content blocks above a per-model minimum token count.
Below the threshold the API silently ignores `cache_control`. Thresholds vary
by model — Sonnet 4.5 caches from ~1024 tokens, Haiku 4.5 from ~4096. Verify
current thresholds at https://docs.anthropic.com/en/docs/build-with-claude/prompt-caching
before tuning prompts for cache hits.
"""

from __future__ import annotations

from typing import Any


def system_prompt(text: str, *, cache: bool = True) -> list[dict[str, Any]]:
    """Build a system prompt as a list of content blocks.

    When cache=True, adds a cache_control marker with ephemeral type.
    The API will cache this block for 5 minutes, reducing input token
    costs on repeated calls with the same system prompt.

    Args:
        text: The system prompt text.
        cache: Whether to add cache_control. Defaults to True.

    Returns:
        A list of content blocks suitable for the `system` parameter
        of call_claude().
    """
    block: dict[str, Any] = {
        "type": "text",
        "text": text,
    }
    if cache:
        block["cache_control"] = {"type": "ephemeral"}
    return [block]


def system_prompt_with_context(
    base: str,
    context: str,
    *,
    cache_base: bool = True,
) -> list[dict[str, Any]]:
    """Build a system prompt with a cached base and dynamic context.

    The base portion (instructions, role definition) is cached since it
    stays the same across calls. The context portion (per-request data)
    is appended without caching.

    Security: `context` is concatenated into the system prompt verbatim.
    Callers are responsible for wrapping any user-originated content in
    explicit delimiters (Anthropic recommends XML tags) to mitigate prompt
    injection. Example:

        safe_context = f"<customer_data>\\n{customer_input}\\n</customer_data>"

    Args:
        base: The static system prompt (instructions, role, etc.).
        context: Dynamic context for this specific request. Must be
            delimiter-wrapped if sourced from user input.
        cache_base: Whether to cache the base block. Defaults to True.

    Returns:
        A list of content blocks for call_claude()'s system parameter.
    """
    blocks: list[dict[str, Any]] = []

    base_block: dict[str, Any] = {
        "type": "text",
        "text": base,
    }
    if cache_base:
        base_block["cache_control"] = {"type": "ephemeral"}
    blocks.append(base_block)

    blocks.append(
        {
            "type": "text",
            "text": context,
        }
    )

    return blocks
