"""Fixture validation tests.

Every JSON file under `apps/mckesson-onboard-bff-customer/src/app/data/` must round-trip through the
Pydantic schemas in shared_api without data loss. Also asserts that every
`fieldRef` on a RequirementsConfigItem resolves to a real field on the
customer schema (catches typos at test time rather than at runtime).
"""

from __future__ import annotations

import json

import pytest
from app.data.fixtures import load_archetypes, load_customers, load_insights, load_requirements
from shared_api.schemas import (
    AIInsightItem,
    ArchetypeDefinition,
    ArchetypeEnum,
    CustomerProfile,
    RequirementsConfigItem,
)


class TestCustomersFixture:
    def test_loads(self) -> None:
        customers = load_customers()
        assert len(customers) == 5
        assert all(isinstance(c, CustomerProfile) for c in customers)

    def test_one_per_archetype(self) -> None:
        archetypes = {c.archetype for c in load_customers()}
        assert archetypes == set(ArchetypeEnum)

    def test_hero_customer_is_patel(self) -> None:
        patel = next(c for c in load_customers() if c.id == "cust-patel-ophthalmology")
        assert patel.business_info.dba == "Patel Ophthalmology"
        assert patel.business_info.specialty == "Ophthalmology - Retina"
        assert patel.archetype == ArchetypeEnum.independent_pharmacy
        # HIN is the scripted warning case from the Figma frame
        hin_verification = next(v for v in patel.verifications if v.type == "hin")
        assert hin_verification.status == "warning"

    def test_round_trip_is_lossless(self) -> None:
        """model_dump(by_alias=True) → validate returns an equivalent object."""
        for customer in load_customers():
            dumped = customer.model_dump(by_alias=True)
            rehydrated = CustomerProfile.model_validate(dumped)
            assert rehydrated == customer

    def test_round_trip_json_serializable(self) -> None:
        """model_dump must produce a JSON-serializable payload (no datetimes, etc.)."""
        for customer in load_customers():
            dumped = customer.model_dump(by_alias=True)
            json.dumps(dumped)  # raises if any value is non-JSON

    def test_verification_ids_are_globally_unique(self) -> None:
        # B1.9 override_warning targets a verification by id. Globally-unique
        # slugs let the action route resolve a verification without first
        # threading customer_id through, and catch fixture-author copy-paste
        # mistakes at test time.
        seen: set[str] = set()
        for customer in load_customers():
            for verification in customer.verifications:
                assert verification.id, f"empty id on {customer.id}/{verification.type}"
                assert verification.id not in seen, f"duplicate verification id: {verification.id}"
                seen.add(verification.id)


class TestArchetypesFixture:
    def test_loads(self) -> None:
        archetypes = load_archetypes()
        assert len(archetypes) == 5
        assert all(isinstance(a, ArchetypeDefinition) for a in archetypes)

    def test_covers_all_archetypes(self) -> None:
        ids = {a.id for a in load_archetypes()}
        assert ids == set(ArchetypeEnum)

    def test_round_trip_is_lossless(self) -> None:
        for archetype in load_archetypes():
            dumped = archetype.model_dump(by_alias=True)
            assert ArchetypeDefinition.model_validate(dumped) == archetype


class TestRequirementsFixture:
    def test_loads(self) -> None:
        requirements = load_requirements()
        assert len(requirements) > 0
        assert all(isinstance(r, RequirementsConfigItem) for r in requirements)

    def test_round_trip_is_lossless(self) -> None:
        for item in load_requirements():
            dumped = item.model_dump(by_alias=True)
            assert RequirementsConfigItem.model_validate(dumped) == item

    def test_every_field_ref_resolves_on_customer_schema(self) -> None:
        """field_ref must point at a real path under CustomerProfile."""
        for item in load_requirements():
            if item.field_ref is None:
                continue
            _assert_path_exists(CustomerProfile, item.field_ref)

    def test_default_requirements_reference_known_items(self) -> None:
        """Every id in ArchetypeDefinition.default_requirements must exist in the catalogue."""
        catalogue_ids = {r.id for r in load_requirements()}
        for archetype in load_archetypes():
            for req_id in archetype.default_requirements:
                assert req_id in catalogue_ids, (
                    f"Archetype '{archetype.id}' references unknown requirement '{req_id}'"
                )

    def test_applies_to_archetypes_are_valid(self) -> None:
        valid = set(ArchetypeEnum)
        for item in load_requirements():
            assert set(item.applies_to_archetypes).issubset(valid)


class TestInsightsFixture:
    def test_loads(self) -> None:
        insights = load_insights()
        assert len(insights) == 5
        assert all(isinstance(i, AIInsightItem) for i in insights)

    def test_one_per_customer(self) -> None:
        # The home page renders insights[0]; one entry per customer keeps
        # the demo deterministic and matches the seed in customers.json.
        customer_ids = {c.id for c in load_customers()}
        insight_customer_ids = {i.customer_id for i in load_insights()}
        assert insight_customer_ids == customer_ids

    def test_round_trip_is_lossless(self) -> None:
        for insight in load_insights():
            dumped = insight.model_dump(by_alias=True)
            assert AIInsightItem.model_validate(dumped) == insight

    def test_returns_fresh_list_per_call(self) -> None:
        # Documented contract in fixtures.py: "Cached values are returned
        # as fresh lists ... a caller that mutates the returned list
        # cannot corrupt subsequent calls."
        first = load_insights()
        first.append(first[0])
        first.pop()
        first.clear()
        second = load_insights()
        assert len(second) == 5


def _assert_path_exists(model: type, path: str) -> None:
    """Walk a dotted Pydantic field path and raise if any segment is missing."""
    current = model
    segments = path.split(".")
    for i, segment in enumerate(segments):
        fields = getattr(current, "model_fields", None)
        if fields is None or segment not in fields:
            pytest.fail(f"field_ref '{path}' invalid at segment '{segment}' (index {i})")
        annotation = fields[segment].annotation
        # Unwrap Optional[X] → X
        origin_args = getattr(annotation, "__args__", None)
        if origin_args:
            non_none = [a for a in origin_args if a is not type(None)]
            if non_none:
                annotation = non_none[0]
        current = annotation
