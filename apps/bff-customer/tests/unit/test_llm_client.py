"""Tests for L1.1 Claude API client, prompts, and tools.

Uses a mock Anthropic client — no real API calls.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock, patch

import anthropic
import pytest
from anthropic.types import Message, TextBlock, ToolUseBlock, Usage
from app.llm.client import (
    MAX_TOKENS_CEILING,
    MODEL_HAIKU,
    MODEL_SONNET,
    call_claude,
    get_client,
    reset_client,
)
from app.llm.prompts import system_prompt, system_prompt_with_context
from app.llm.tools import (
    define_tool,
    extract_json,
    extract_text,
    extract_tool_calls,
    format_tool_result,
)

# --- Helpers ---


def _make_message(
    content: list[Any],
    stop_reason: str = "end_turn",
    input_tokens: int = 100,
    output_tokens: int = 50,
    model: str = MODEL_SONNET,
) -> Message:
    return Message(
        id="msg_test",
        type="message",
        role="assistant",
        model=model,
        content=content,
        stop_reason=stop_reason,
        stop_sequence=None,
        usage=Usage(input_tokens=input_tokens, output_tokens=output_tokens),
    )


# --- client.py tests ---


class TestModelConstants:
    def test_sonnet_is_non_empty_string(self) -> None:
        assert isinstance(MODEL_SONNET, str) and MODEL_SONNET

    def test_haiku_is_non_empty_string(self) -> None:
        # MODEL_HAIKU is not yet used in app code — wired in L1.5 evals.
        # Smoke test ensures the constant is not silently blanked.
        assert isinstance(MODEL_HAIKU, str) and MODEL_HAIKU


class TestGetClient:
    def setup_method(self) -> None:
        reset_client()

    def teardown_method(self) -> None:
        reset_client()

    @patch.dict("os.environ", {"ANTHROPIC_API_KEY": "sk-test-key"})
    def test_creates_client(self) -> None:
        client = get_client()
        assert client is not None

    @patch.dict("os.environ", {"ANTHROPIC_API_KEY": "sk-test-key"})
    def test_returns_singleton(self) -> None:
        c1 = get_client()
        c2 = get_client()
        assert c1 is c2

    def test_missing_key_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY is not set"):
            get_client()


class TestCallClaude:
    @patch("app.llm.client.get_client")
    def test_successful_call_returns_message(self, mock_get: MagicMock) -> None:
        mock_client = MagicMock()
        mock_get.return_value = mock_client
        expected = _make_message([TextBlock(type="text", text="Hello")])
        mock_client.messages.create.return_value = expected

        result = call_claude(messages=[{"role": "user", "content": "Hi"}])

        assert result is expected
        mock_client.messages.create.assert_called_once()

    @patch("app.llm.client.get_client")
    def test_passes_system_prompt(self, mock_get: MagicMock) -> None:
        mock_client = MagicMock()
        mock_get.return_value = mock_client
        mock_client.messages.create.return_value = _make_message(
            [TextBlock(type="text", text="OK")]
        )

        sys = [{"type": "text", "text": "Be helpful", "cache_control": {"type": "ephemeral"}}]
        call_claude(messages=[{"role": "user", "content": "Hi"}], system=sys)

        kwargs = mock_client.messages.create.call_args.kwargs
        assert kwargs["system"] == sys

    @patch("app.llm.client.get_client")
    def test_passes_tools(self, mock_get: MagicMock) -> None:
        mock_client = MagicMock()
        mock_get.return_value = mock_client
        mock_client.messages.create.return_value = _make_message(
            [TextBlock(type="text", text="OK")]
        )

        tools = [{"name": "test_tool", "description": "A tool", "input_schema": {}}]
        call_claude(
            messages=[{"role": "user", "content": "Hi"}],
            tools=tools,
        )

        kwargs = mock_client.messages.create.call_args.kwargs
        assert kwargs["tools"] == tools

    @patch("app.llm.client.get_client")
    def test_omits_none_optional_params(self, mock_get: MagicMock) -> None:
        mock_client = MagicMock()
        mock_get.return_value = mock_client
        mock_client.messages.create.return_value = _make_message(
            [TextBlock(type="text", text="OK")]
        )

        call_claude(messages=[{"role": "user", "content": "Hi"}])

        kwargs = mock_client.messages.create.call_args.kwargs
        assert "system" not in kwargs
        assert "tools" not in kwargs
        assert "temperature" not in kwargs
        assert "stop_sequences" not in kwargs

    def test_rejects_unknown_model(self) -> None:
        with pytest.raises(ValueError, match="Unsupported model"):
            call_claude(
                messages=[{"role": "user", "content": "Hi"}],
                model="gpt-4",
            )

    def test_rejects_max_tokens_over_ceiling(self) -> None:
        with pytest.raises(ValueError, match="max_tokens"):
            call_claude(
                messages=[{"role": "user", "content": "Hi"}],
                max_tokens=MAX_TOKENS_CEILING + 1,
            )

    def test_rejects_non_positive_max_tokens(self) -> None:
        with pytest.raises(ValueError, match="max_tokens"):
            call_claude(messages=[{"role": "user", "content": "Hi"}], max_tokens=0)

    @patch("app.llm.client.get_client")
    def test_accepts_haiku(self, mock_get: MagicMock) -> None:
        mock_client = MagicMock()
        mock_get.return_value = mock_client
        mock_client.messages.create.return_value = _make_message(
            [TextBlock(type="text", text="OK")],
            model=MODEL_HAIKU,
        )

        call_claude(messages=[{"role": "user", "content": "Hi"}], model=MODEL_HAIKU)

        kwargs = mock_client.messages.create.call_args.kwargs
        assert kwargs["model"] == MODEL_HAIKU

    @patch("app.llm.client.get_client")
    def test_api_error_is_logged_and_reraised(self, mock_get: MagicMock) -> None:
        mock_client = MagicMock()
        mock_get.return_value = mock_client
        mock_client.messages.create.side_effect = anthropic.APIError(
            message="rate limited",
            request=MagicMock(),
            body=None,
        )

        with pytest.raises(anthropic.APIError):
            call_claude(messages=[{"role": "user", "content": "Hi"}])

    @patch("app.llm.client.get_client")
    def test_api_timeout_error_is_logged_and_reraised(self, mock_get: MagicMock) -> None:
        # APITimeoutError subclasses APIError, so the existing except APIError
        # catch in client.py handles it — this test pins the contract so a
        # future refactor that narrows the catch can't silently swallow
        # timeouts.
        mock_client = MagicMock()
        mock_get.return_value = mock_client
        mock_client.messages.create.side_effect = anthropic.APITimeoutError(
            request=MagicMock(),
        )

        with pytest.raises(anthropic.APITimeoutError):
            call_claude(messages=[{"role": "user", "content": "Hi"}])

    @patch("app.llm.client.get_client")
    def test_api_status_error_is_logged_and_reraised(self, mock_get: MagicMock) -> None:
        mock_client = MagicMock()
        mock_get.return_value = mock_client
        mock_response = MagicMock()
        mock_response.status_code = 429
        mock_response.request = MagicMock()
        mock_response.headers = {}
        mock_client.messages.create.side_effect = anthropic.APIStatusError(
            message="rate limited",
            response=mock_response,
            body=None,
        )

        with pytest.raises(anthropic.APIStatusError) as exc_info:
            call_claude(messages=[{"role": "user", "content": "Hi"}])
        assert exc_info.value.status_code == 429


# --- prompts.py tests ---


class TestSystemPrompt:
    def test_with_cache(self) -> None:
        blocks = system_prompt("You are helpful.")
        assert len(blocks) == 1
        assert blocks[0]["type"] == "text"
        assert blocks[0]["text"] == "You are helpful."
        assert blocks[0]["cache_control"] == {"type": "ephemeral"}

    def test_without_cache(self) -> None:
        blocks = system_prompt("You are helpful.", cache=False)
        assert "cache_control" not in blocks[0]


class TestSystemPromptWithContext:
    def test_two_blocks(self) -> None:
        blocks = system_prompt_with_context("Base instructions.", "Customer: Patel")
        assert len(blocks) == 2
        assert blocks[0]["text"] == "Base instructions."
        assert blocks[0]["cache_control"] == {"type": "ephemeral"}
        assert blocks[1]["text"] == "Customer: Patel"
        assert "cache_control" not in blocks[1]

    def test_no_cache_on_base(self) -> None:
        blocks = system_prompt_with_context("Base.", "Context.", cache_base=False)
        assert "cache_control" not in blocks[0]


# --- tools.py tests ---


class TestExtractText:
    def test_single_text_block(self) -> None:
        msg = _make_message([TextBlock(type="text", text="Hello")])
        assert extract_text(msg) == "Hello"

    def test_multiple_text_blocks(self) -> None:
        msg = _make_message(
            [
                TextBlock(type="text", text="Hello"),
                TextBlock(type="text", text="World"),
            ]
        )
        assert extract_text(msg) == "Hello\nWorld"

    def test_no_text_blocks(self) -> None:
        msg = _make_message(
            [
                ToolUseBlock(type="tool_use", id="tu_1", name="test", input={}),
            ]
        )
        assert extract_text(msg) == ""

    def test_mixed_content(self) -> None:
        msg = _make_message(
            [
                TextBlock(type="text", text="Before"),
                ToolUseBlock(type="tool_use", id="tu_1", name="test", input={}),
                TextBlock(type="text", text="After"),
            ]
        )
        assert extract_text(msg) == "Before\nAfter"


class TestExtractToolCalls:
    def test_extracts_tool_use_blocks(self) -> None:
        tool = ToolUseBlock(type="tool_use", id="tu_1", name="test", input={"a": 1})
        msg = _make_message([TextBlock(type="text", text="Hi"), tool])
        result = extract_tool_calls(msg)
        assert len(result) == 1
        assert result[0].name == "test"

    def test_empty_when_no_tools(self) -> None:
        msg = _make_message([TextBlock(type="text", text="Hi")])
        assert extract_tool_calls(msg) == []


class TestExtractJson:
    def test_plain_json(self) -> None:
        msg = _make_message([TextBlock(type="text", text='{"key": "value"}')])
        assert extract_json(msg) == {"key": "value"}

    def test_json_in_code_fence(self) -> None:
        msg = _make_message([TextBlock(type="text", text='```json\n{"key": "value"}\n```')])
        assert extract_json(msg) == {"key": "value"}

    def test_json_with_backticks_inside_value(self) -> None:
        text = '```json\n{"code": "use ```triple``` backticks"}\n```'
        msg = _make_message([TextBlock(type="text", text=text)])
        assert extract_json(msg) == {"code": "use ```triple``` backticks"}

    def test_no_text_raises(self) -> None:
        msg = _make_message(
            [
                ToolUseBlock(type="tool_use", id="tu_1", name="test", input={}),
            ]
        )
        with pytest.raises(ValueError, match="No text content"):
            extract_json(msg)

    def test_invalid_json_raises(self) -> None:
        msg = _make_message([TextBlock(type="text", text="not json")])
        with pytest.raises(json.JSONDecodeError):
            extract_json(msg)


class TestDefineTool:
    def test_basic_tool(self) -> None:
        tool = define_tool("my_tool", "Does stuff", {"type": "object"})
        assert tool["name"] == "my_tool"
        assert tool["description"] == "Does stuff"
        assert tool["input_schema"] == {"type": "object"}
        assert "cache_control" not in tool

    def test_cached_tool(self) -> None:
        tool = define_tool("my_tool", "Does stuff", {"type": "object"}, cache=True)
        assert tool["cache_control"] == {"type": "ephemeral"}


class TestFormatToolResult:
    def test_string_content(self) -> None:
        result = format_tool_result("tu_1", "done")
        assert result == {
            "type": "tool_result",
            "tool_use_id": "tu_1",
            "content": "done",
            "is_error": False,
        }

    def test_dict_serialized(self) -> None:
        result = format_tool_result("tu_1", {"status": "ok"})
        assert result["content"] == '{"status": "ok"}'

    def test_error_flag(self) -> None:
        result = format_tool_result("tu_1", "failed", is_error=True)
        assert result["is_error"] is True
