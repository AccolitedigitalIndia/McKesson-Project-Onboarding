"""Deterministic archetype classification.

Pure-function first pass for `POST /intake/classify`. The LLM fallback in
`routes/intake.py` only fires when this layer returns `needs_clarification`
and the candidate set is genuinely ambiguous — keeping hot paths off the
Claude API entirely.

Rule order is first-match-wins. Rules are intentionally simple and
evidence-driven: presence/absence of regulated identifiers carries more
weight than free-text hints, because the former are impossible to fabricate
by accident and the latter are user-editable marketing copy.
"""

from __future__ import annotations

import re

from shared_api.schemas import (
    ArchetypeEnum,
    ClassificationConfidence,
    ClassifyRequest,
    ClassifyResponse,
)

_ALL_ARCHETYPES: list[ArchetypeEnum] = list(ArchetypeEnum)

# Keyword stoplist: small, high-signal, lowercase. Each entry is a (pattern,
# archetype) pair; pattern is matched against `free_text_description` and
# `practice_type_hint` combined. Word-boundary regex avoids "gpo" matching
# "gpoalimentary" or similar.
_KEYWORD_RULES: list[tuple[re.Pattern[str], ArchetypeEnum]] = [
    (
        re.compile(r"\bindependent pharmacy\b", re.IGNORECASE),
        ArchetypeEnum.independent_pharmacy,
    ),
    (
        re.compile(r"\bcompound(?:ing)? pharmacy\b", re.IGNORECASE),
        ArchetypeEnum.independent_pharmacy,
    ),
    (
        re.compile(r"\b(?:group purchasing|gpo)\b", re.IGNORECASE),
        ArchetypeEnum.gpo,
    ),
    (
        re.compile(r"\b(?:idn|integrated delivery network|hospital system)\b", re.IGNORECASE),
        ArchetypeEnum.healthcare_network,
    ),
    (
        re.compile(r"\bhealthcare network\b", re.IGNORECASE),
        ArchetypeEnum.healthcare_network,
    ),
    (
        re.compile(
            r"\b(?:ltc|long[- ]term care|skilled nursing|nursing facility|assisted living)\b",
            re.IGNORECASE,
        ),
        ArchetypeEnum.ltc_facility,
    ),
    (
        re.compile(r"\b(?:dme|durable medical equipment|medical supply)\b", re.IGNORECASE),
        ArchetypeEnum.other,
    ),
]


def _has(value: str | None) -> bool:
    return value is not None and value.strip() != ""


def classify(request: ClassifyRequest) -> ClassifyResponse:
    """Classify an intake request into an archetype deterministically.

    Returns a ClassifyResponse with confidence in {high, medium, needs_clarification}.
    The `low` confidence level is reserved for LLM-resolved cases (see
    routes/intake.py).
    """
    has_dea = _has(request.dea)
    has_npi = _has(request.npi)
    has_gln = _has(request.gln)
    has_hin = _has(request.hin)
    has_state_license = _has(request.state_license_number)

    # Rule 1: DEA + state license + NPI, no GLN/HIN → independent_pharmacy.
    if has_dea and has_state_license and has_npi and not has_gln and not has_hin:
        return ClassifyResponse(
            archetype=ArchetypeEnum.independent_pharmacy,
            confidence=ClassificationConfidence.high,
            reasoning=(
                "DEA + state license + NPI present, no GLN/HIN — independent pharmacy profile."
            ),
            candidates=[ArchetypeEnum.independent_pharmacy],
        )

    # Rule 2: GLN + HIN present without DEA; disambiguate by NPI presence.
    # DEA excluded here so a pharmacy that separately holds GLN/HIN falls
    # through to the conflict rule rather than being misclassified as GPO.
    if has_gln and has_hin and not has_dea:
        if has_npi:
            return ClassifyResponse(
                archetype=ArchetypeEnum.healthcare_network,
                confidence=ClassificationConfidence.high,
                reasoning="GLN + HIN + NPI — clinical delivery network identifiers.",
                candidates=[ArchetypeEnum.healthcare_network],
            )
        return ClassifyResponse(
            archetype=ArchetypeEnum.gpo,
            confidence=ClassificationConfidence.high,
            reasoning="GLN + HIN without NPI — purchasing organization, not clinical.",
            candidates=[ArchetypeEnum.gpo],
        )

    # Rule 3: NPI + state license + LTC-shaped text → ltc_facility.
    text_blob = _text_blob(request)
    if has_npi and has_state_license and _is_ltc_shaped(request, text_blob):
        return ClassifyResponse(
            archetype=ArchetypeEnum.ltc_facility,
            confidence=ClassificationConfidence.medium,
            reasoning="NPI + state license with long-term-care indicators in specialty or hint.",
            candidates=[ArchetypeEnum.ltc_facility],
        )

    # Rule 4: Keyword-only match (no decisive identifiers).
    keyword_hit = _first_keyword_match(text_blob)
    if keyword_hit is not None:
        return ClassifyResponse(
            archetype=keyword_hit,
            confidence=ClassificationConfidence.medium,
            reasoning=f"Matched {keyword_hit.value} via keyword evidence in practice description.",
            candidates=[keyword_hit],
        )

    # Rule 5: Conflicting identifiers (DEA + GLN + HIN all present) — crosses
    # archetype boundaries. Surface the conflict set so the LLM has a concrete
    # candidate list to reconcile against.
    if has_dea and has_gln and has_hin:
        return ClassifyResponse(
            archetype=None,
            confidence=ClassificationConfidence.needs_clarification,
            reasoning=(
                "DEA + GLN + HIN together cross archetype boundaries (pharmacy vs. network/GPO)."
            ),
            candidates=[
                ArchetypeEnum.independent_pharmacy,
                ArchetypeEnum.healthcare_network,
                ArchetypeEnum.gpo,
            ],
        )

    # Rule 6: Empty or near-empty profile — nothing to classify on.
    return ClassifyResponse(
        archetype=None,
        confidence=ClassificationConfidence.needs_clarification,
        reasoning="Insufficient signals to classify deterministically.",
        candidates=_ALL_ARCHETYPES,
    )


def _text_blob(request: ClassifyRequest) -> str:
    parts = [
        request.legal_name or "",
        request.specialty or "",
        request.practice_type_hint or "",
        request.free_text_description or "",
    ]
    return " ".join(parts).lower()


def _is_ltc_shaped(request: ClassifyRequest, text_blob: str) -> bool:
    if _has(request.state_license_number) and request.state_license_number is not None:
        if request.state_license_number.upper().startswith("LTC-"):
            return True
    ltc_keywords = ("nursing", "long-term", "long term", "skilled", "ltc", "assisted living")
    return any(keyword in text_blob for keyword in ltc_keywords)


def _first_keyword_match(text_blob: str) -> ArchetypeEnum | None:
    for pattern, archetype in _KEYWORD_RULES:
        if pattern.search(text_blob):
            return archetype
    return None
