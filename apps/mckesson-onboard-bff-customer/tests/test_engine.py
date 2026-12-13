"""B1.5 hybrid rules engine.

The engine is a pure function over fixture data + workflow Markdown.
Tests parametrize over the 5 archetypes to satisfy the property-style
distinctness check from the B1.5 acceptance criteria, and exercise the
filter/override paths against fixture customers.
"""

from __future__ import annotations

import pytest
from app.data.fixtures import load_archetypes, load_customers
from app.workflows.engine import resolve_for_customer, resolve_for_fields
from shared_api.schemas import ArchetypeEnum, ClassificationConfidence

_ALL_ARCHETYPES: list[ArchetypeEnum] = list(ArchetypeEnum)


def _customer_for(archetype: ArchetypeEnum):
    for c in load_customers():
        if c.archetype == archetype:
            return c
    raise AssertionError(f"No fixture customer for archetype '{archetype.value}'")


@pytest.mark.parametrize("archetype", _ALL_ARCHETYPES)
def test_engine_resolves_for_each_archetype(archetype: ArchetypeEnum) -> None:
    # Acceptance: every archetype yields a non-empty required-fields set
    # and a coherent EngineResult — proves the engine traverses
    # archetypes.json + verify_customer_data.md without surprises.
    customer = _customer_for(archetype)
    result = resolve_for_customer(customer, archetype)

    assert result.archetype == archetype
    assert len(result.required_fields) > 0, "every archetype must declare required fields"
    assert result.required_documents, "every archetype must declare required documents"


def test_engine_required_fields_are_distinct_per_archetype() -> None:
    # Property-style distinctness: no two archetypes have an identical
    # required-fields set. This is the maintainability claim from B1.5
    # acceptance — if two archetypes converge on the same field set,
    # there's no point in having both.
    field_sets = {
        a: resolve_for_customer(_customer_for(a), a).required_fields for a in _ALL_ARCHETYPES
    }
    seen: dict[frozenset[str], ArchetypeEnum] = {}
    for archetype, fields in field_sets.items():
        prior = seen.get(fields)
        assert prior is None, (
            f"Archetypes '{prior}' and '{archetype}' share an identical required-fields set"
        )
        seen[fields] = archetype


def test_engine_required_documents_are_distinct_per_archetype() -> None:
    doc_sets = {
        a: resolve_for_customer(_customer_for(a), a).required_documents for a in _ALL_ARCHETYPES
    }
    seen: dict[frozenset[str], ArchetypeEnum] = {}
    for archetype, docs in doc_sets.items():
        prior = seen.get(docs)
        assert prior is None, (
            f"Archetypes '{prior}' and '{archetype}' share an identical required-documents set"
        )
        seen[docs] = archetype


@pytest.mark.parametrize("archetype", _ALL_ARCHETYPES)
def test_engine_preselected_items_match_archetype_default_sequence(
    archetype: ArchetypeEnum,
) -> None:
    # The order in EngineResult.preselected_items is contractual — F1 / I1
    # consumers render these top-of-list. Drift between archetypes.json's
    # defaultRequirements and the engine's preselected_items would silently
    # reorder the UI.
    customer = _customer_for(archetype)
    result = resolve_for_customer(customer, archetype)
    expected = next(a for a in load_archetypes() if a.id == archetype).default_requirements
    assert list(result.preselected_items) == expected


@pytest.mark.parametrize("archetype", _ALL_ARCHETYPES)
def test_engine_clean_fixture_returns_satisfied(archetype: ArchetypeEnum) -> None:
    # All five fixture customers are clean; the engine should report
    # zero exceptions and completion=True for each. If a fixture later
    # adds a deliberately-broken field, this test is the canary.
    customer = _customer_for(archetype)
    result = resolve_for_customer(customer, archetype)
    assert result.validation_exceptions == ()
    assert result.completion is True
    assert result.confidence == ClassificationConfidence.high


def test_engine_missing_required_field_produces_exception() -> None:
    # Independent pharmacy requires DEA. Wipe it via override and confirm
    # the engine flags the missing field — a regression here means the
    # `_filter_exceptions_to_archetype` filter is too eager.
    customer = _customer_for(ArchetypeEnum.independent_pharmacy)
    result = resolve_for_customer(
        customer,
        ArchetypeEnum.independent_pharmacy,
        fields_override={"dea": ""},
    )

    missing = [
        e
        for e in result.validation_exceptions
        if e.exception_type == "missing_required_field" and e.field == "dea"
    ]
    assert len(missing) == 1
    assert result.completion is False
    # missing_required_field caps confidence at medium.
    assert result.confidence == ClassificationConfidence.medium


def test_engine_filters_conditional_field_exceptions() -> None:
    # verify_customer_data.md lists `gln` and `hin` as required, but the
    # parser strips the conditional clauses — runtime.resolve() therefore
    # over-reports those fields for an independent_pharmacy customer.
    # The engine must drop those false positives because GLN/HIN aren't
    # in independent_pharmacy.required_fields.
    customer = _customer_for(ArchetypeEnum.independent_pharmacy)
    result = resolve_for_customer(customer, ArchetypeEnum.independent_pharmacy)
    spurious = [
        e
        for e in result.validation_exceptions
        if e.exception_type == "missing_required_field" and e.field in {"gln", "hin"}
    ]
    assert spurious == []


def test_engine_invalid_format_passes_through_filter() -> None:
    # Format errors are never filtered by archetype — a malformed value
    # is a problem regardless of whether the field was required. Pin
    # this so a future filter-tightening doesn't drop format errors.
    customer = _customer_for(ArchetypeEnum.independent_pharmacy)
    result = resolve_for_customer(
        customer, ArchetypeEnum.independent_pharmacy, fields_override={"npi": "not-a-number"}
    )
    invalid = [
        e
        for e in result.validation_exceptions
        if e.exception_type == "invalid_format" and e.field == "npi"
    ]
    assert len(invalid) == 1


def test_engine_passes_through_classifier_confidence_when_clean() -> None:
    # Caller-supplied classifier_confidence flows through the aggregator
    # untouched when there are no validation problems.
    customer = _customer_for(ArchetypeEnum.independent_pharmacy)
    result = resolve_for_customer(
        customer,
        ArchetypeEnum.independent_pharmacy,
        classifier_confidence=ClassificationConfidence.medium,
    )
    assert result.confidence == ClassificationConfidence.medium


def test_engine_result_is_immutable() -> None:
    customer = _customer_for(ArchetypeEnum.independent_pharmacy)
    result = resolve_for_customer(customer, ArchetypeEnum.independent_pharmacy)
    # frozenset rejects .add; tuple rejects assignment + lacks .append.
    with pytest.raises(AttributeError):
        result.required_fields.add("foo")  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        result.preselected_items.append("foo")  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        result.preselected_items[0] = "foo"  # type: ignore[index]


def test_sanitize_strips_regulatory_identifier_values() -> None:
    # The engine's flatten helper writes raw identifiers into WorkflowContext.fields
    # for runtime.resolve() — those regexes need the actual values. Anything bound
    # for evaluate_exception() must go through sanitize_fields_for_llm first, or
    # PII reaches the Claude prompt via runtime._build_context_prompt.
    from app.workflows.engine import sanitize_fields_for_llm

    raw = {
        "legal_name": "Patel Ophthalmology",
        "tax_id": "12-3456789",
        "dea": "DE9876543",
        "npi": "1234567890",
        "gln": None,
        "hin": "  ",
        "state_license_number": "OH-RX-12345",
        "email": "office@patel-ophthalmology.example.com",
        "contact_email": "amit.patel@patel-ophthalmology.example.com",
    }
    safe = sanitize_fields_for_llm(raw)

    for sensitive in (
        "tax_id",
        "dea",
        "npi",
        "state_license_number",
        "email",
        "contact_email",
    ):
        assert sensitive not in safe, f"{sensitive} value leaked into LLM payload"
    assert safe["legal_name"] == "Patel Ophthalmology"
    # Whitespace-only and None values don't count as "present". Sorted set
    # mixes regulatory identifiers and contact channels — see the comment on
    # _LLM_SENSITIVE_FIELDS for why both flavors share one list.
    assert safe["identifiers_present"] == [
        "contact_email",
        "dea",
        "email",
        "npi",
        "state_license_number",
        "tax_id",
    ]


def test_sanitize_preserves_non_sensitive_fields_verbatim() -> None:
    from app.workflows.engine import sanitize_fields_for_llm

    raw = {"legal_name": "Acme", "city": "Columbus", "state": "OH"}
    safe = sanitize_fields_for_llm(raw)
    assert safe["legal_name"] == "Acme"
    assert safe["city"] == "Columbus"
    assert safe["state"] == "OH"
    assert safe["identifiers_present"] == []


def test_resolve_for_fields_matches_resolve_for_customer_on_clean_input() -> None:
    # The flat-fields entry point exists for /onboarding/save where the
    # session has no CustomerProfile. For a fully-populated field map
    # derived from a fixture customer, the two entry points must agree
    # — same archetype, same exceptions, same confidence — otherwise
    # /save and /validation would drift from each other.
    from app.workflows.engine import _flatten_customer_fields

    customer = _customer_for(ArchetypeEnum.independent_pharmacy)
    fields = _flatten_customer_fields(customer)
    via_customer = resolve_for_customer(customer, ArchetypeEnum.independent_pharmacy)
    via_fields = resolve_for_fields(ArchetypeEnum.independent_pharmacy, fields)
    assert via_customer.required_fields == via_fields.required_fields
    assert via_customer.validation_exceptions == via_fields.validation_exceptions
    assert via_customer.confidence == via_fields.confidence
    assert via_customer.completion == via_fields.completion


def test_resolve_for_fields_detects_missing_required_field() -> None:
    # /save's primary use case: the session has accumulated some fields
    # but not all required ones. Pass a sparse map and confirm the engine
    # flags the missing dea (required for independent_pharmacy).
    result = resolve_for_fields(
        ArchetypeEnum.independent_pharmacy,
        {"legal_name": "Patel Ophthalmology", "tax_id": "12-3456789"},
    )
    missing = [
        e
        for e in result.validation_exceptions
        if e.exception_type == "missing_required_field" and e.field == "dea"
    ]
    assert len(missing) == 1
    assert result.confidence == ClassificationConfidence.medium
    assert result.completion is False


def test_engine_unknown_archetype_raises_keyerror() -> None:
    # Defensive — archetypes.json must contain every ArchetypeEnum member.
    # No archetypes are missing today, so we patch the engine's `load_archetypes`
    # call site to simulate a fixture-integrity bug. Patching the call site (vs.
    # the underlying lru_cached `_archetypes_cached`) keeps the test independent
    # of fixtures.py internals.
    from unittest.mock import patch

    from app.workflows.engine import _archetype_def

    trimmed = [a for a in load_archetypes() if a.id != ArchetypeEnum.other]
    with patch("app.workflows.engine.load_archetypes", return_value=trimmed):
        with pytest.raises(KeyError):
            _archetype_def(ArchetypeEnum.other)
