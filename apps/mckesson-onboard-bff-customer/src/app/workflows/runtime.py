"""Hybrid workflow runtime.

Two entry points:
- resolve() — deterministic happy-path. No LLM call. Validates context
  against the workflow's required fields and validation rules. Returns
  either `satisfied` or an `ExceptionState` describing what's wrong.
- evaluate_exception() — LLM-powered. Routes to the Claude API with a
  cached system prompt referencing the relevant workflow and exception.

resolve() is intended to be <50ms (pure Python).
evaluate_exception() is intended to be <3s (single Claude call).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, cast

from anthropic.types import Message
from app.llm.client import call_claude
from app.llm.loop import run_loop
from app.llm.prompts import system_prompt_with_context
from app.llm.workflow_tools import default_workflow_tools
from app.logging import get_logger
from app.workflows.markdown_parser import WorkflowDefinition

log = get_logger(__name__)

# Supported validation rule forms (keep narrow; B1.5 will extend)
_MATCHES_RE = re.compile(r"matches\s+`([^`]+)`")

# SECURITY: bound value length before regex matching to mitigate ReDoS.
# Regex patterns come from workflow definitions (dev-authored in PoC, but
# B1.5 may make them user-configurable). Values come from customer input.
# 512 chars covers all realistic identifiers and short free-text fields.
_MAX_VALUE_LEN = 512


@dataclass
class WorkflowContext:
    """Runtime data evaluated against a workflow."""

    fields: dict[str, Any] = field(default_factory=dict)
    # Free-form metadata (archetype, customer id, etc.) — used in LLM prompts
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExceptionState:
    """A workflow exception detected by resolve().

    Attributes:
        exception_type: Exception category (matches a key in
            workflow_def.exception_instructions).
        field: Field name that triggered the exception, if applicable.
        detail: Server-internal description. May include validation regex
            patterns, raw error messages, or other information unsafe to
            surface to end users. Use for logs and for Claude's context
            (evaluate_exception), never as a user-facing message.
        user_message: Safe user-facing description. Guaranteed free of
            regexes, pattern names, or raw exception text. Empty string
            means no pre-rendered user copy is available and callers
            should defer to evaluate_exception for user-facing content.
    """

    exception_type: str
    field: str | None = None
    detail: str = ""
    user_message: str = ""


@dataclass
class ResolveResult:
    """Outcome of resolve().

    Note: `exceptions` may include archetype- or dependency-conditional
    fields that don't actually apply to the current context — the parser
    strips conditions (see markdown_parser._parse_required_fields), so
    resolve() intentionally over-reports. Callers should group these by
    `exception_type` and issue one evaluate_exception call per type; the
    LLM reconciles the over-report against the runtime archetype using
    the raw Markdown carried in the system prompt.
    """

    satisfied: bool
    exceptions: list[ExceptionState] = field(default_factory=list)


def resolve(context: WorkflowContext, workflow_def: WorkflowDefinition) -> ResolveResult:
    """Deterministic happy-path resolution. No LLM call.

    Checks required fields are present and non-empty, then evaluates
    any validation rules. Returns a ResolveResult with accumulated
    exceptions (empty if satisfied).
    """
    exceptions: list[ExceptionState] = []

    for name in workflow_def.required_fields:
        if _is_missing(context.fields.get(name)):
            msg = f"Field '{name}' is required but not provided."
            exceptions.append(
                ExceptionState(
                    exception_type="missing_required_field",
                    field=name,
                    detail=msg,
                    user_message=msg,
                )
            )

    for name, rule in workflow_def.validation_rules.items():
        value = context.fields.get(name)
        if _is_missing(value):
            continue  # already reported as missing if required
        exception = _evaluate_rule(name, str(value), rule)
        if exception is not None:
            exceptions.append(exception)

    return ResolveResult(satisfied=len(exceptions) == 0, exceptions=exceptions)


def _is_missing(value: Any) -> bool:
    """True if value is None or a string that's empty/whitespace-only."""
    if value is None:
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    return False


def _evaluate_rule(field_name: str, value: str, rule: str) -> ExceptionState | None:
    """Evaluate a single validation rule against a value."""
    if len(value) > _MAX_VALUE_LEN:
        msg = f"Field '{field_name}' exceeds maximum length ({_MAX_VALUE_LEN} chars)."
        return ExceptionState(
            exception_type="invalid_format",
            field=field_name,
            detail=msg,
            user_message=msg,
        )
    matches = _MATCHES_RE.search(rule)
    if matches is not None:
        pattern = matches.group(1)
        try:
            if re.fullmatch(pattern, value) is None:
                # detail keeps the pattern (for logs + Claude context);
                # user_message stays generic to avoid leaking the regex.
                return ExceptionState(
                    exception_type="invalid_format",
                    field=field_name,
                    detail=f"Field '{field_name}' does not match pattern: {pattern}",
                    user_message=f"Field '{field_name}' has an invalid format.",
                )
        except re.error as e:
            log.warning("workflow_rule_regex_error", field=field_name, error=str(e))
            return ExceptionState(
                exception_type="invalid_rule",
                field=field_name,
                detail=f"Validation rule regex error: {e}",
                user_message=f"Field '{field_name}' could not be validated.",
            )
    # Unknown rule forms are silently accepted; B1.5 will extend the vocabulary
    return None


def evaluate_exception(
    context: WorkflowContext,
    exception_type: str,
    workflow_def: WorkflowDefinition,
    *,
    tools: list[dict[str, Any]] | None = None,
    model: str | None = None,
    max_tokens: int = 1024,
) -> Message:
    """Route an exception to the Claude API for LLM-powered evaluation.

    The system prompt references the full Markdown workflow (cached) so
    Claude has complete context. The user message surfaces the specific
    exception and runtime context.

    Batching contract: resolve() over-reports conditional required fields
    (see ResolveResult). Callers should dedupe ResolveResult.exceptions by
    `exception_type` and invoke this function once per unique type — the
    LLM reconciles all fields of that type against the archetype in a
    single call, using the conditions preserved in raw_markdown. One call
    per ExceptionState is the foot-gun: it scales LLM traffic linearly
    with over-reports.

    Args:
        context: WorkflowContext with fields + metadata for the request.
        exception_type: The exception key (must match a key in workflow_def.exception_instructions).
        workflow_def: Parsed workflow definition.
        tools: Optional tool set override. Defaults to default_workflow_tools.
        model: Optional model override; defaults to call_claude's default (Sonnet).
        max_tokens: Max output tokens. Defaults to 1024.

    Returns:
        The Claude Message response. Callers extract tool calls or text
        via app.llm.tools helpers.

    Raises:
        KeyError: If exception_type is not defined in workflow_def.exception_instructions.
    """
    instruction = workflow_def.exception_instructions.get(exception_type)
    if instruction is None:
        raise KeyError(
            f"Exception '{exception_type}' not defined in workflow '{workflow_def.name}'"
        )

    base_prompt = _build_base_system_prompt(workflow_def)
    context_prompt = _build_context_prompt(context, exception_type, instruction)

    system = system_prompt_with_context(base_prompt, context_prompt)
    user_content = (
        f"Evaluate the '{exception_type}' exception. "
        "Respond with a tool call only. Do not write any preamble, explanation, "
        "or summary text — the tool arguments carry the full response."
    )
    messages = [{"role": "user", "content": user_content}]

    call_kwargs: dict[str, Any] = {
        "messages": messages,
        "system": system,
        "tools": tools if tools is not None else default_workflow_tools(),
        "max_tokens": max_tokens,
    }
    if model is not None:
        call_kwargs["model"] = model

    return cast(Message, call_claude(**call_kwargs))


def evaluate_exception_via_loop(
    context: WorkflowContext,
    exception_type: str,
    workflow_def: WorkflowDefinition,
    *,
    tools: list[dict[str, Any]] | None = None,
    model: str | None = None,
    max_tokens: int = 1024,
) -> Message:
    """Same contract as `evaluate_exception`, routed through `run_loop`.

    Today's verify_customer_data tools (`suggest_next_steps`,
    `request_clarification`) are **terminal** — the response IS the
    answer; there is no server-side action to execute. So the loop
    runs exactly one iteration: `should_continue` returns False after
    the first response, breaking before any tool handler is invoked
    (loop.py:147–154). The result is one Claude API call, identical
    in token spend to `evaluate_exception`, with the agentic-loop
    telemetry surface attached.

    When a future exception type adds non-terminal tools (e.g. a
    `lookup_field_guidance` that Claude calls before committing a
    suggestion), this function is the seam: swap in a real tool
    handler and a `should_continue` predicate that allows iteration
    until Claude returns a terminal `commit_*`-shaped tool call.

    Mirrors `evaluate_exception`'s argument shape exactly so callers
    can swap between the two without other plumbing changes.
    """
    instruction = workflow_def.exception_instructions.get(exception_type)
    if instruction is None:
        raise KeyError(
            f"Exception '{exception_type}' not defined in workflow '{workflow_def.name}'"
        )

    base_prompt = _build_base_system_prompt(workflow_def)
    context_prompt = _build_context_prompt(context, exception_type, instruction)

    system = system_prompt_with_context(base_prompt, context_prompt)
    user_content = (
        f"Evaluate the '{exception_type}' exception. "
        "Respond with a tool call only. Do not write any preamble, explanation, "
        "or summary text — the tool arguments carry the full response."
    )
    messages: list[dict[str, Any]] = [{"role": "user", "content": user_content}]

    result = run_loop(
        messages=messages,
        tools=tools if tools is not None else default_workflow_tools(),
        tool_handler=_unreachable_tool_handler,
        system=system,
        model=model,
        max_tokens=max_tokens,
        max_iterations=1,
        should_continue=_stop_after_first_response,
    )
    return cast(Message, result.response)


def _stop_after_first_response(_response: Message, _iteration: int) -> bool:
    """should_continue predicate that breaks the loop after iteration 1.

    Terminal-decision tools encode their answer in the tool_use block
    itself; executing the no-op handler would only produce log noise.
    Returning False here makes `run_loop` break before tool execution
    (loop.py:147–154) — the response is preserved on `LoopResult.response`.
    """
    return False


def _unreachable_tool_handler(name: str, _input_data: dict[str, Any]) -> Any:
    """Tool handler for the terminal-tool early-stop path. Never invoked
    under `_stop_after_first_response`; if it ever is, a non-terminal
    tool slipped into the workflow without a matching loop strategy.
    """
    log.error("evaluate_exception_via_loop_unreachable_handler", tool_name=name)
    raise AssertionError(
        f"evaluate_exception_via_loop tool_handler invoked for {name!r}; "
        "non-terminal tool requires a real handler + should_continue update."
    )


def _build_base_system_prompt(workflow_def: WorkflowDefinition) -> str:
    """The static portion of the system prompt — cached across calls."""
    # SECURITY: raw_markdown is embedded verbatim. Safe in the PoC because
    # workflow definitions are dev-authored files. Before B1.5 wires this to
    # any user-editable input path, sanitize raw_markdown against prompt
    # injection (e.g. strip/neutralize instruction-shaped text).
    return (
        "You are a workflow exception resolver for a customer onboarding system.\n"
        "You will be given a workflow definition in Markdown and an exception type.\n"
        "Use the provided tools to propose a resolution.\n\n"
        "=== WORKFLOW DEFINITION ===\n"
        f"{workflow_def.raw_markdown}"
    )


def _build_context_prompt(
    context: WorkflowContext,
    exception_type: str,
    instruction: str,
) -> str:
    """The per-request context — not cached.

    SECURITY: fields and metadata may be user-derived once B1.5 wires intake
    data into WorkflowContext. Wrap both in XML tags so Claude treats their
    contents as data rather than instructions (prompt-injection mitigation,
    per the guidance in prompts.system_prompt_with_context).
    """
    # Callers must pass JSON-serializable values in context.fields/metadata;
    # non-serializable values will raise TypeError rather than being silently
    # stringified (safer for PII/object leakage).
    fields_json = json.dumps(context.fields, indent=2, sort_keys=True)
    metadata_json = json.dumps(context.metadata, indent=2, sort_keys=True)
    return (
        f"Exception type: {exception_type}\n\n"
        f"Instruction from workflow: {instruction}\n\n"
        f"<runtime_fields>\n{fields_json}\n</runtime_fields>\n\n"
        f"<runtime_metadata>\n{metadata_json}\n</runtime_metadata>"
    )
