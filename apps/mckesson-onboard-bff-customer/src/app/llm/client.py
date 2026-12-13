"""Claude API client with prompt caching, retries, and structured logging.

Provides call_claude() as the single entry point for all LLM interactions.
Every call is logged with latency, model, and token counts via structlog.
"""

from __future__ import annotations

import os
import time
from typing import Any, cast

import anthropic
from anthropic.types import Message
from app.logging import get_logger

log = get_logger(__name__)

# Model constants — Sonnet for runtime, Haiku for bulk/eval.
# NOTE: the SDK does not validate model IDs at construction time — a typo only
# surfaces on first call. Before a live demo, verify these are current and
# non-deprecated via:
#   - docs page:   https://docs.anthropic.com/en/docs/about-claude/models
#   - models API:  curl https://api.anthropic.com/v1/models -H "x-api-key: $ANTHROPIC_API_KEY"
#   - console playground: https://console.anthropic.com/
MODEL_SONNET = "claude-sonnet-4-5-20250929"
MODEL_HAIKU = "claude-haiku-4-5-20251001"
DEFAULT_MODEL = MODEL_SONNET

# Allowlist for call_claude — rejects typos and blocks arbitrary model IDs from
# reaching billing (e.g. a future debug route or config forwarding user input).
ALLOWED_MODELS = frozenset({MODEL_SONNET, MODEL_HAIKU})

# Upper bound on max_tokens — bounds per-call cost and latency against a caller
# (or user input reaching a caller) passing an unbounded value. Well under
# Sonnet/Haiku 4.5's 64K output cap; raise deliberately if a workflow needs it.
MAX_TOKENS_CEILING = 16384

# Retry configuration.
# H1 TODO: add per-user/per-session rate limiting at the FastAPI layer (e.g.
# slowapi or a Redis token bucket keyed on JWT `sub`) before any LLM endpoint
# is exposed beyond the internal demo audience. SDK-level retries cap burst on
# Anthropic-side errors but do nothing to bound total spend from a tight loop.
DEFAULT_MAX_RETRIES = 2
DEFAULT_TIMEOUT = 60.0

# Singleton: avoids re-reading env and re-creating the HTTP connection pool
# on every call. Safe under a single-process uvicorn worker (PoC). Add a
# threading.Lock if moving to multi-threaded workers in H1.
_client: anthropic.Anthropic | None = None


def get_client() -> anthropic.Anthropic:
    """Return a singleton Anthropic client, instantiated from ANTHROPIC_API_KEY."""
    global _client  # noqa: PLW0603
    if _client is None:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. Add it to apps/mckesson-onboard-bff-customer/.env "
                "or export it in your shell."
            )
        client = anthropic.Anthropic(
            api_key=api_key,
            max_retries=DEFAULT_MAX_RETRIES,
            timeout=DEFAULT_TIMEOUT,
        )
        # Drop the local binding so the key does not appear in any traceback
        # frame locals rendered by structlog's format_exc_info processor.
        del api_key
        _client = client
    return _client


def call_claude(
    *,
    messages: list[dict[str, Any]],
    system: str | list[dict[str, Any]] | None = None,
    model: str = DEFAULT_MODEL,
    max_tokens: int = 4096,
    tools: list[dict[str, Any]] | None = None,
    temperature: float | None = None,
    stop_sequences: list[str] | None = None,
) -> Message:
    """Call the Claude API with structured logging and prompt caching.

    Args:
        messages: Conversation messages in Anthropic format.
        system: System prompt — string or list of content blocks with
            cache_control markers (see prompts.py).
        model: Model ID. Defaults to Sonnet.
        max_tokens: Maximum tokens in the response.
        tools: Tool definitions for tool use.
        temperature: Sampling temperature (omit for default).
        stop_sequences: Stop sequences.

    Returns:
        The Anthropic Message response.

    Raises:
        anthropic.APIError: On API-level failures after retries.
        RuntimeError: If ANTHROPIC_API_KEY is not configured.
        ValueError: If `model` is not in ALLOWED_MODELS, or `max_tokens`
            is not in [1, MAX_TOKENS_CEILING].
    """
    if model not in ALLOWED_MODELS:
        raise ValueError(f"Unsupported model: {model!r}. Must be one of {sorted(ALLOWED_MODELS)}")
    if max_tokens < 1 or max_tokens > MAX_TOKENS_CEILING:
        raise ValueError(f"max_tokens={max_tokens} outside [1, {MAX_TOKENS_CEILING}]")

    client = get_client()

    kwargs: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": messages,
    }

    if system is not None:
        kwargs["system"] = system
    if tools is not None:
        kwargs["tools"] = tools
    if temperature is not None:
        kwargs["temperature"] = temperature
    if stop_sequences is not None:
        kwargs["stop_sequences"] = stop_sequences

    start = time.monotonic()
    try:
        response = client.messages.create(**kwargs)
    except anthropic.APIStatusError as e:
        duration_ms = round((time.monotonic() - start) * 1000, 2)
        log.error(
            "claude_api_error",
            model=model,
            status_code=e.status_code,
            duration_ms=duration_ms,
        )
        raise
    except anthropic.APIError:
        duration_ms = round((time.monotonic() - start) * 1000, 2)
        log.error(
            "claude_api_error",
            model=model,
            duration_ms=duration_ms,
        )
        raise

    duration_ms = round((time.monotonic() - start) * 1000, 2)
    usage = response.usage

    log.info(
        "claude_api_call",
        model=response.model,
        stop_reason=response.stop_reason,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_creation_input_tokens=usage.cache_creation_input_tokens or 0,
        cache_read_input_tokens=usage.cache_read_input_tokens or 0,
        duration_ms=duration_ms,
    )

    return cast(Message, response)


def reset_client() -> None:
    """Reset the singleton client. Useful for testing."""
    global _client  # noqa: PLW0603
    _client = None
