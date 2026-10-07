"""Pure-function tests for app.rules.archetype_classifier.classify.

No FastAPI, no Claude — the deterministic layer should stand on its own.
Every rule in classify() has at least one case here; the LLM seam is
covered separately in test_routes_intake.py.
"""

from __future__ import annotations

import pytest
from app.rules.archetype_classifier import classify
from shared_api.schemas import ArchetypeEnum, ClassificationConfidence, ClassifyRequest


def test_rule_1_independent_pharmacy_from_dea_state_license_npi() -> None:
    result = classify(
        ClassifyRequest(dea="AB1234567", npi="1234567890", state_license_number="PH-12345")
    )
    assert result.archetype == ArchetypeEnum.independent_pharmacy
    assert result.confidence == ClassificationConfidence.high


def test_rule_1_does_not_fire_when_gln_is_also_present() -> None:
    # Rule 1 requires NOT(has_gln or has_hin). A pharmacy that also happens
    # to hold a GLN should fall through to later rules rather than being
    # locked in as independent_pharmacy — this guards the "no GLN/HIN"
    # clause in the classifier's Rule 1 branch.
    result = classify(
        ClassifyRequest(
            dea="AB1234567",
            npi="1234567890",
            state_license_number="PH-12345",
            gln="1234567890123",
        )
    )
    assert result.archetype != ArchetypeEnum.independent_pharmacy


def test_rule_2_healthcare_network_from_gln_hin_npi() -> None:
    result = classify(ClassifyRequest(gln="1234567890123", hin="123456789", npi="1234567890"))
    assert result.archetype == ArchetypeEnum.healthcare_network
    assert result.confidence == ClassificationConfidence.high


def test_rule_2_gpo_from_gln_hin_without_npi() -> None:
    result = classify(ClassifyRequest(gln="1234567890123", hin="123456789"))
    assert result.archetype == ArchetypeEnum.gpo
    assert result.confidence == ClassificationConfidence.high


def test_rule_3_ltc_from_specialty_and_state_license() -> None:
    result = classify(
        ClassifyRequest(
            npi="1234567890",
            state_license_number="LTC-98765",
            specialty="skilled nursing facility",
        )
    )
    assert result.archetype == ArchetypeEnum.ltc_facility
    assert result.confidence == ClassificationConfidence.medium


def test_rule_3_ltc_from_license_prefix_alone() -> None:
    # LTC- prefix on the state license is a stronger structural signal than
    # the text blob — regression for future changes to _is_ltc_shaped.
    result = classify(
        ClassifyRequest(
            npi="1234567890",
            state_license_number="LTC-55555",
            specialty="general medicine",
        )
    )
    assert result.archetype == ArchetypeEnum.ltc_facility


@pytest.mark.parametrize(
    "description,expected",
    [
        ("we are an independent pharmacy", ArchetypeEnum.independent_pharmacy),
        ("group purchasing organization for the region", ArchetypeEnum.gpo),
        ("regional hospital system", ArchetypeEnum.healthcare_network),
        ("assisted living and long-term care facility", ArchetypeEnum.ltc_facility),
        ("durable medical equipment supplier", ArchetypeEnum.other),
    ],
)
def test_rule_4_keyword_match_without_identifiers(
    description: str, expected: ArchetypeEnum
) -> None:
    result = classify(ClassifyRequest(free_text_description=description))
    assert result.archetype == expected
    assert result.confidence == ClassificationConfidence.medium


def test_rule_5_dea_plus_gln_plus_hin_flags_conflict_for_llm() -> None:
    # DEA + GLN + HIN together crosses archetype boundaries. Must return
    # needs_clarification with multi-candidate so the intake route hands
    # off to Claude rather than picking the wrong identifier set.
    result = classify(ClassifyRequest(dea="AB1234567", gln="1234567890123", hin="123456789"))
    assert result.archetype is None
    assert result.confidence == ClassificationConfidence.needs_clarification
    assert len(result.candidates) >= 2


def test_rule_6_empty_request_returns_needs_clarification_with_all_candidates() -> None:
    result = classify(ClassifyRequest())
    assert result.archetype is None
    assert result.confidence == ClassificationConfidence.needs_clarification
    # All 5 archetypes offered when we have nothing at all to go on.
    assert set(result.candidates) == set(ArchetypeEnum)


def test_identifiers_outrank_misleading_keyword_hint() -> None:
    # Free-text says "GPO" but the identifier shape is pharmacy. Identifiers
    # win because Rule 1 fires before Rule 4.
    result = classify(
        ClassifyRequest(
            dea="AB1234567",
            npi="1234567890",
            state_license_number="PH-12345",
            free_text_description="a GPO-like buying group",
        )
    )
    assert result.archetype == ArchetypeEnum.independent_pharmacy


def test_blank_strings_treated_as_absent() -> None:
    # _has() strips whitespace; a field set to "   " should not count as
    # present or Rule 1 would fire incorrectly.
    result = classify(ClassifyRequest(dea="   ", npi="1234567890", state_license_number="PH-12345"))
    # No archetype classifies on NPI + state license alone (no LTC shape),
    # so this should fall through rules 1-3.
    assert result.archetype != ArchetypeEnum.independent_pharmacy
