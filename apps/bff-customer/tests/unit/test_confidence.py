"""B1.5 confidence aggregator.

Pure function — these tests pin the policy in `compute_confidence`:
needs_clarification short-circuits, missing fields and broker problems
cap at medium, otherwise the classifier's reading passes through.
"""

from __future__ import annotations

import pytest
from app.rules.confidence import BrokerStatusBundle, compute_confidence, confidence_to_float
from app.workflows.runtime import ExceptionState
from shared_api.schemas import (
    AccreditationLookupStatusEnum,
    ClassificationConfidence,
    CreditLookupStatusEnum,
    DeaLookupStatusEnum,
)


def test_needs_clarification_short_circuits() -> None:
    # Even with clean validation, an unclassifiable customer stays
    # unclassifiable. No downstream signal can rescue that.
    result = compute_confidence(
        ClassificationConfidence.needs_clarification,
        validation_exceptions=[],
    )
    assert result == ClassificationConfidence.needs_clarification


def test_clean_validation_passes_through_classifier_confidence() -> None:
    result = compute_confidence(
        ClassificationConfidence.high,
        validation_exceptions=[],
    )
    assert result == ClassificationConfidence.high


def test_missing_required_field_caps_at_medium() -> None:
    exc = ExceptionState(exception_type="missing_required_field", field="dea")
    result = compute_confidence(
        ClassificationConfidence.high,
        validation_exceptions=[exc],
    )
    assert result == ClassificationConfidence.medium


def test_invalid_format_does_not_cap() -> None:
    # Format errors are not the same as missing data — a malformed value
    # tells us *something*, so the policy chose not to penalise classifier
    # confidence on its own. This test pins that (non-obvious) decision.
    exc = ExceptionState(exception_type="invalid_format", field="tax_id")
    result = compute_confidence(
        ClassificationConfidence.high,
        validation_exceptions=[exc],
    )
    assert result == ClassificationConfidence.high


def test_low_classifier_with_missing_field_stays_low() -> None:
    # Capping is a ceiling, not a floor — `low` classifier confidence
    # plus a missing field should remain `low`, not get pushed up to medium.
    exc = ExceptionState(exception_type="missing_required_field", field="dea")
    result = compute_confidence(
        ClassificationConfidence.low,
        validation_exceptions=[exc],
    )
    assert result == ClassificationConfidence.low


def test_broker_dea_not_found_caps_at_medium() -> None:
    bundle = BrokerStatusBundle(dea=DeaLookupStatusEnum.not_found)
    result = compute_confidence(
        ClassificationConfidence.high,
        validation_exceptions=[],
        broker_status=bundle,
    )
    assert result == ClassificationConfidence.medium


def test_broker_accreditation_inactive_caps_at_medium() -> None:
    bundle = BrokerStatusBundle(accreditation=AccreditationLookupStatusEnum.inactive)
    result = compute_confidence(
        ClassificationConfidence.high,
        validation_exceptions=[],
        broker_status=bundle,
    )
    assert result == ClassificationConfidence.medium


def test_broker_credit_poor_caps_at_medium() -> None:
    bundle = BrokerStatusBundle(credit=CreditLookupStatusEnum.poor)
    result = compute_confidence(
        ClassificationConfidence.high,
        validation_exceptions=[],
        broker_status=bundle,
    )
    assert result == ClassificationConfidence.medium


def test_all_brokers_ok_passes_classifier_through() -> None:
    bundle = BrokerStatusBundle(
        dea=DeaLookupStatusEnum.valid,
        accreditation=AccreditationLookupStatusEnum.active,
        credit=CreditLookupStatusEnum.good,
    )
    result = compute_confidence(
        ClassificationConfidence.high,
        validation_exceptions=[],
        broker_status=bundle,
    )
    assert result == ClassificationConfidence.high


def test_credit_watch_is_treated_as_ok() -> None:
    # `watch` means "the broker has the customer on a list but isn't
    # rejecting them". Policy decision: ok-ish. This test pins that, so a
    # later policy change has to update this assertion explicitly.
    bundle = BrokerStatusBundle(credit=CreditLookupStatusEnum.watch)
    result = compute_confidence(
        ClassificationConfidence.high,
        validation_exceptions=[],
        broker_status=bundle,
    )
    assert result == ClassificationConfidence.high


def test_none_broker_fields_carry_no_signal() -> None:
    # An empty bundle (no broker called) is the same as broker_status=None.
    bundle = BrokerStatusBundle()
    result = compute_confidence(
        ClassificationConfidence.high,
        validation_exceptions=[],
        broker_status=bundle,
    )
    assert result == ClassificationConfidence.high


@pytest.mark.parametrize(
    ("confidence", "expected"),
    [
        (ClassificationConfidence.high, 0.9),
        (ClassificationConfidence.medium, 0.7),
        (ClassificationConfidence.low, 0.4),
        (ClassificationConfidence.needs_clarification, 0.2),
    ],
)
def test_confidence_to_float_maps_each_bucket(
    confidence: ClassificationConfidence, expected: float
) -> None:
    # Pin the exact mapping — the contract layer (SaveResponse,
    # OnboardingState) carries the float, and a frontend that renders
    # this as a percentage will pick up any drift.
    assert confidence_to_float(confidence) == expected


def test_confidence_to_float_preserves_rank_ordering() -> None:
    # The four floats must monotonically follow the enum's _RANK order so
    # a future frontend "compare two saves" feature can rely on numeric
    # ordering matching the qualitative ordering.
    floats = [
        confidence_to_float(c)
        for c in (
            ClassificationConfidence.needs_clarification,
            ClassificationConfidence.low,
            ClassificationConfidence.medium,
            ClassificationConfidence.high,
        )
    ]
    assert floats == sorted(floats)
