"""Confidence aggregator.

Combines signals from the deterministic archetype classifier, the
deterministic verification engine (workflows.runtime.resolve), and
optionally the third-party brokers into a single typed reading on the
existing `ClassificationConfidence` enum.

Pure function. No side effects, no LLM calls. Routes that need a
numeric value can derive one downstream — this module deliberately
keeps the boundary at the enum so /intake/classify and B1.6's
/onboarding/* don't have to agree on a scale.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.workflows.runtime import ExceptionState
from shared_api.schemas import (
    AccreditationLookupStatusEnum,
    ClassificationConfidence,
    CreditLookupStatusEnum,
    DeaLookupStatusEnum,
)


@dataclass(frozen=True)
class BrokerStatusBundle:
    """Triplet of broker statuses captured during verification.

    Each field is optional — a customer may not have hit every broker
    yet (and some archetypes don't require all three). `None` means the
    lookup hasn't run, NOT that it returned `not_found`.
    """

    dea: DeaLookupStatusEnum | None = None
    accreditation: AccreditationLookupStatusEnum | None = None
    credit: CreditLookupStatusEnum | None = None


# Higher index = higher confidence. Used for `_cap` — a ceiling
# expressed as an enum value. needs_clarification is lowest because
# it's the only outcome that means "we couldn't decide at all".
_RANK: tuple[ClassificationConfidence, ...] = (
    ClassificationConfidence.needs_clarification,
    ClassificationConfidence.low,
    ClassificationConfidence.medium,
    ClassificationConfidence.high,
)


def compute_confidence(
    classifier_confidence: ClassificationConfidence,
    validation_exceptions: Sequence[ExceptionState],
    *,
    broker_status: BrokerStatusBundle | None = None,
) -> ClassificationConfidence:
    """Aggregate signals into a single confidence reading.

    Policy (priority order):
    1. classifier=needs_clarification short-circuits — nothing downstream
       can rescue an unclassifiable customer.
    2. Any `missing_required_field` exception caps the result at medium.
    3. A broker reporting `not_found` / `expired` / `invalid` / `inactive`
       on a required identifier caps the result at medium.
    4. Otherwise pass the classifier's confidence through.
    """
    if classifier_confidence == ClassificationConfidence.needs_clarification:
        return ClassificationConfidence.needs_clarification

    result = classifier_confidence

    if any(exc.exception_type == "missing_required_field" for exc in validation_exceptions):
        result = _cap(result, ClassificationConfidence.medium)

    if broker_status is not None and _broker_indicates_problem(broker_status):
        result = _cap(result, ClassificationConfidence.medium)

    return result


def _cap(
    value: ClassificationConfidence,
    ceiling: ClassificationConfidence,
) -> ClassificationConfidence:
    """Return whichever of `value` and `ceiling` ranks lower."""
    return value if _RANK.index(value) <= _RANK.index(ceiling) else ceiling


# Representative floats for the four enum buckets, used at the engine→contract
# boundary (SaveResponse.confidence_score, OnboardingState.confidence_score).
# The frontend renders this as an "AI confidence" percentage; the values are
# anchored to the bucket's intuition rather than measured. The module's
# canonical type stays the enum — callers should only reach for this mapper
# when crossing into the float-typed contract layer.
_CONFIDENCE_FLOATS: dict[ClassificationConfidence, float] = {
    ClassificationConfidence.high: 0.9,
    ClassificationConfidence.medium: 0.7,
    ClassificationConfidence.low: 0.4,
    ClassificationConfidence.needs_clarification: 0.2,
}


def confidence_to_float(confidence: ClassificationConfidence) -> float:
    return _CONFIDENCE_FLOATS[confidence]


# Statuses that mean the broker has a positive answer about the identifier.
# Anything outside these sets is treated as a problem signal and caps the
# aggregate confidence at medium — including `not_found` (we couldn't verify),
# `expired`, `invalid`, `inactive`, or `poor`. `None` is "didn't ask yet" and
# carries no signal either way (handled by the caller passing `None` for that
# field).
_DEA_OK: frozenset[DeaLookupStatusEnum] = frozenset({DeaLookupStatusEnum.valid})
_ACCREDITATION_OK: frozenset[AccreditationLookupStatusEnum] = frozenset(
    {AccreditationLookupStatusEnum.active}
)
_CREDIT_OK: frozenset[CreditLookupStatusEnum] = frozenset(
    {CreditLookupStatusEnum.good, CreditLookupStatusEnum.watch}
)


def _broker_indicates_problem(bundle: BrokerStatusBundle) -> bool:
    if bundle.dea is not None and bundle.dea not in _DEA_OK:
        return True
    if bundle.accreditation is not None and bundle.accreditation not in _ACCREDITATION_OK:
        return True
    if bundle.credit is not None and bundle.credit not in _CREDIT_OK:
        return True
    return False
