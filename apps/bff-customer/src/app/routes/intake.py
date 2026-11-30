from __future__ import annotations

from typing import Any

import anthropic
import httpx
from app import debug_controls
from app.auth import CurrentUser
from app.limiter import limiter
from app.llm.tools import extract_tool_calls
from app.llm.workflow_tools import classify_archetype_tools
from app.logging import get_logger
from app.rules.archetype_classifier import classify
from app.workflows.registry import load_workflow
from app.workflows.runtime import WorkflowContext, evaluate_exception
from authz_core import requires
from fastapi import APIRouter, Body, Request, Response
from fastapi.openapi.models import Example
from shared_api.schemas import (
    ArchetypeEnum,
    ClassificationConfidence,
    ClassifyRequest,
    ClassifyResponse,
)

log = get_logger(__name__)

router = APIRouter()

_LLM_CONFIDENCE_MAP = {
    "high": ClassificationConfidence.high,
    "medium": ClassificationConfidence.medium,
    "low": ClassificationConfidence.low,
}

# httpx.Request requires a URL to instantiate; the synthetic raise below
# never hits the wire, but pinning the SDK's actual endpoint keeps the
# constructor argument honest if a future SDK version validates it.
_ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"

# PII-bearing fields whose values never leave this process. The LLM classifier
# only needs to know which were provided. Two flavors: regulatory identifiers
# (tax_id/EIN, DEA, NPI, GLN, HIN, state license — compliance-sensitive) and
# direct contact channels (email, contact_email — directly identifying). None
# are archetype signals on their own.
#
# Kept in sync with `app.workflows.engine._LLM_SENSITIVE_FIELDS` — duplicated
# by design so each call site carries the security note next to its code.
# email/contact_email aren't on ClassifyRequest today, but the entries are
# defensive: if the schema gains them, the sanitizer already covers them.
_LLM_SENSITIVE_FIELDS = {
    "tax_id",
    "dea",
    "npi",
    "gln",
    "hin",
    "state_license_number",
    "email",
    "contact_email",
}


def _sanitize_for_llm(body: ClassifyRequest) -> dict[str, Any]:
    raw = body.model_dump(exclude_none=True)
    safe: dict[str, Any] = {k: v for k, v in raw.items() if k not in _LLM_SENSITIVE_FIELDS}
    safe["identifiers_present"] = sorted(
        k for k in raw if k in _LLM_SENSITIVE_FIELDS and str(raw[k]).strip()
    )
    return safe


_CLASSIFY_REQUEST_EXAMPLES: dict[str, Example] = {
    "patel_independent_pharmacy": Example(
        summary="Patel Ophthalmology — independent pharmacy archetype",
        value={
            "legalName": "Patel Retina Specialists, LLC",
            "specialty": "Ophthalmology - Retina",
            "freeTextDescription": "Solo-practice retina clinic, ~12 staff.",
        },
    ),
    "ambiguous_needs_llm": Example(
        summary="Ambiguous — triggers LLM fallback",
        value={
            "legalName": "Northshore Medical Group",
            "freeTextDescription": "Multi-site group, mix of clinics and pharmacy.",
        },
    ),
}

_CLASSIFY_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "deterministic_high": {
                        "summary": "Deterministic match — no LLM call",
                        "value": {
                            "archetype": "independent_pharmacy",
                            "confidence": "high",
                            "reasoning": (
                                "Specialty + legal name match the independent_pharmacy archetype."
                            ),
                            "candidates": ["independent_pharmacy"],
                            "clarifyingQuestion": None,
                        },
                    },
                    "llm_fallback": {
                        "summary": "Ambiguous — LLM-annotated medium confidence",
                        "value": {
                            "archetype": "healthcare_network",
                            "confidence": "medium",
                            "reasoning": (
                                "Mixed signals; LLM weighted multi-site "
                                "description toward healthcare_network."
                            ),
                            "candidates": ["healthcare_network", "gpo"],
                            "clarifyingQuestion": (
                                "Are member sites centrally owned, or are "
                                "they an affiliated buying group?"
                            ),
                        },
                    },
                }
            }
        }
    },
    422: {
        "description": "Request body failed Pydantic validation",
        "content": {
            "application/json": {
                "examples": {
                    "legal_name_too_long": {
                        "summary": "legalName exceeds 256-char limit",
                        "value": {
                            "detail": [
                                {
                                    "type": "string_too_long",
                                    "loc": ["body", "legalName"],
                                    "msg": "String should have at most 256 characters",
                                    "input": "Patel Retina Specialists, " + ("LLC, " * 60),
                                    "ctx": {"max_length": 256},
                                }
                            ]
                        },
                    },
                }
            }
        },
    },
}


# Rate limit below default (20/min) caps Claude spend against a stuck retry
# loop on the front-end. The LLM fallback only fires for ambiguous requests,
# so this ceiling is generous in practice.
@router.post(
    "/intake/classify",
    response_model=ClassifyResponse,
    responses=_CLASSIFY_RESPONSES,
)
@requires("wizard.access")
@limiter.limit("20/minute")  # type: ignore[untyped-decorator]
async def intake_classify(
    request: Request,
    response: Response,
    user: CurrentUser,
    body: ClassifyRequest = Body(openapi_examples=_CLASSIFY_REQUEST_EXAMPLES),
) -> ClassifyResponse:
    deterministic = classify(body)

    if deterministic.confidence != ClassificationConfidence.needs_clarification:
        log.info(
            "intake_classify_deterministic",
            archetype=deterministic.archetype.value if deterministic.archetype else None,
            confidence=deterministic.confidence.value,
            user_id=user.user_id,
        )
        return deterministic

    # Ambiguous case — hand off to Claude. Graceful-degradation contract:
    # any API error returns 200 with the deterministic result annotated as
    # `low` confidence, so a flaky Claude doesn't break the demo flow.
    try:
        if debug_controls.get_claude_timeout():
            # B1.7 facilitator switch — synthetic raise lands in the
            # existing except block and exercises graceful degradation
            # without burning tokens or hitting the wire.
            raise anthropic.APITimeoutError(request=httpx.Request("POST", _ANTHROPIC_MESSAGES_URL))
        message = evaluate_exception(
            WorkflowContext(
                fields=_sanitize_for_llm(body),
                metadata={
                    "deterministic_confidence": deterministic.confidence.value,
                    "deterministic_candidates": [c.value for c in deterministic.candidates],
                },
            ),
            exception_type="ambiguous_archetype",
            workflow_def=load_workflow("classify_archetype"),
            tools=classify_archetype_tools(),
        )
    except (anthropic.APIError, anthropic.APIConnectionError, anthropic.APITimeoutError) as exc:
        log.warning("intake_classify_llm_error", error=str(exc), user_id=user.user_id)
        return deterministic.model_copy(
            update={
                "confidence": ClassificationConfidence.low,
                "reasoning": (
                    f"{deterministic.reasoning} LLM fallback unavailable; "
                    "best-effort classification returned."
                ),
            }
        )

    tool_calls = extract_tool_calls(message)
    result = _map_tool_calls_to_response(tool_calls, deterministic)
    log.info(
        "intake_classify_llm",
        archetype=result.archetype.value if result.archetype else None,
        confidence=result.confidence.value,
        tool=tool_calls[0].name if tool_calls else None,
        user_id=user.user_id,
    )
    return result


def _map_tool_calls_to_response(
    tool_calls: list[Any], deterministic: ClassifyResponse
) -> ClassifyResponse:
    """Translate a Claude tool_use block into ClassifyResponse.

    Falls back to the deterministic result (with confidence=low) when the
    response contains no usable tool call — guards against Claude emitting
    free-form text or a schema we don't recognize.
    """
    if not tool_calls:
        return deterministic.model_copy(
            update={
                "confidence": ClassificationConfidence.low,
                "reasoning": (
                    f"{deterministic.reasoning} LLM returned no tool call; "
                    "falling back to deterministic result."
                ),
            }
        )

    call = tool_calls[0]
    tool_input = call.input if isinstance(call.input, dict) else {}

    if call.name == "commit_archetype":
        archetype_value = tool_input.get("archetype")
        confidence_value = tool_input.get("confidence", "low")
        reasoning = tool_input.get("reasoning") or "Committed by LLM."
        try:
            archetype = ArchetypeEnum(archetype_value) if archetype_value else None
        except ValueError:
            archetype = None
        confidence = _LLM_CONFIDENCE_MAP.get(confidence_value, ClassificationConfidence.low)
        return ClassifyResponse(
            archetype=archetype,
            confidence=confidence,
            reasoning=reasoning,
            candidates=[archetype] if archetype else deterministic.candidates,
        )

    if call.name == "request_clarification":
        question = tool_input.get("question") or "Please clarify your practice type."
        raw_candidates = tool_input.get("candidate_values") or []
        parsed_candidates: list[ArchetypeEnum] = []
        for value in raw_candidates:
            try:
                parsed_candidates.append(ArchetypeEnum(value))
            except (ValueError, TypeError):
                continue
        return ClassifyResponse(
            archetype=None,
            confidence=ClassificationConfidence.needs_clarification,
            reasoning="LLM requested user clarification to disambiguate archetype.",
            candidates=parsed_candidates or deterministic.candidates,
            clarifying_question=question,
        )

    # Unknown tool name — treat as no-op and degrade gracefully.
    return deterministic.model_copy(
        update={
            "confidence": ClassificationConfidence.low,
            "reasoning": (
                f"{deterministic.reasoning} LLM used unexpected tool {call.name!r}; "
                "falling back to deterministic result."
            ),
        }
    )
