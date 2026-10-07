"""Tool definitions for workflow exception evaluation.

Per course best practices: generic/abstract tool names, descriptive
schemas, validated inputs. These tools are exposed to Claude when the
deterministic workflow engine encounters an exception and needs
LLM-powered resolution.
"""

from __future__ import annotations

from typing import Any

from app.llm.tools import define_tool
from shared_api.schemas import ArchetypeEnum, ClassificationConfidence


def suggest_next_steps_tool() -> dict[str, Any]:
    """Tool that lets Claude recommend user-facing next steps for an exception."""
    return define_tool(  # type: ignore[no-any-return]
        name="suggest_next_steps",
        description=(
            "Recommend concrete next steps the user should take to resolve the "
            "current workflow exception. Use when the user needs guidance on "
            "how to proceed (e.g. missing field, failed validation)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "One-sentence summary of the exception.",
                },
                "steps": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Ordered list of concrete next steps.",
                },
                "can_defer": {
                    "type": "boolean",
                    "description": (
                        "Whether the blocking field can be deferred without breaking the workflow."
                    ),
                },
            },
            "required": ["summary", "steps", "can_defer"],
        },
    )


def request_clarification_tool() -> dict[str, Any]:
    """Tool that lets Claude ask the user a disambiguating question."""
    return define_tool(  # type: ignore[no-any-return]
        name="request_clarification",
        description=(
            "Request a clarifying piece of information from the user when the "
            "provided value is ambiguous and cannot be resolved from context."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "field": {
                    "type": "string",
                    "description": "The field whose value is ambiguous.",
                },
                "question": {
                    "type": "string",
                    "description": "A plainly-worded question to present to the user.",
                },
                "candidate_values": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of plausible values the user may choose from.",
                },
            },
            "required": ["field", "question"],
        },
    )


def commit_archetype_tool() -> dict[str, Any]:
    """Tool that lets Claude commit to a customer archetype when the deterministic
    classifier couldn't decide but the signals in fields + metadata are enough for
    Claude to resolve. Used by /intake/classify's ambiguous_archetype path.
    """
    return define_tool(  # type: ignore[no-any-return]
        name="commit_archetype",
        description=(
            "Commit to a single customer archetype when the runtime signals are "
            "sufficient to classify confidently. Prefer request_clarification when "
            "the user truly needs to choose."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "archetype": {
                    "type": "string",
                    # Derived from the shared enum so this schema never drifts
                    # when H1 extends the archetype set. Same for confidence
                    # below, minus `needs_clarification` which is expressed
                    # via the separate request_clarification tool.
                    "enum": [c.value for c in ArchetypeEnum],
                    "description": "The archetype identifier.",
                },
                "confidence": {
                    "type": "string",
                    "enum": [
                        c.value
                        for c in ClassificationConfidence
                        if c != ClassificationConfidence.needs_clarification
                    ],
                    "description": "Claude's confidence in the classification.",
                },
                "reasoning": {
                    "type": "string",
                    "description": (
                        "One- to two-sentence justification citing the decisive signals "
                        "(identifiers, specialty, free-text hints)."
                    ),
                },
            },
            "required": ["archetype", "confidence", "reasoning"],
        },
    )


def default_workflow_tools() -> list[dict[str, Any]]:
    """Default tool set surfaced to Claude for workflow exception evaluation."""
    return [suggest_next_steps_tool(), request_clarification_tool()]


def classify_archetype_tools() -> list[dict[str, Any]]:
    """Tool set surfaced to Claude for the ambiguous_archetype exception path."""
    return [commit_archetype_tool(), request_clarification_tool()]
