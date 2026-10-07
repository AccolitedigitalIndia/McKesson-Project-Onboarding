"""Unit tests for _derive_confidence in routes/validation.py.

Covers all five branches of the pure function: empty list → None,
any failed → 0.4, any warning (no failed) → 0.7, any pending (no
failed) → 0.7, all passed → 0.9.
Floats are aligned with confidence_to_float() in rules/confidence.py.
"""

from __future__ import annotations

import pytest
from app.routes.validation import _derive_confidence
from shared_api.schemas import (
    RegulatoryVerificationRecord,
    VerificationStatusEnum,
    VerificationTypeEnum,
)


def _record(status: VerificationStatusEnum) -> RegulatoryVerificationRecord:
    return RegulatoryVerificationRecord(
        id="verif-test",
        type=VerificationTypeEnum.npi,
        identifier=None,
        status=status,
        source=None,
        issues=[],
    )


@pytest.mark.parametrize(
    "records,expected",
    [
        # empty → None (no data, no signal)
        ([], None),
        # all passed → high confidence
        ([_record(VerificationStatusEnum.passed)], 0.9),
        ([_record(VerificationStatusEnum.passed), _record(VerificationStatusEnum.passed)], 0.9),
        # any warning, no failed → medium confidence
        ([_record(VerificationStatusEnum.warning)], 0.7),
        ([_record(VerificationStatusEnum.passed), _record(VerificationStatusEnum.warning)], 0.7),
        # any pending, no failed → medium confidence (incomplete verification)
        ([_record(VerificationStatusEnum.pending)], 0.7),
        ([_record(VerificationStatusEnum.passed), _record(VerificationStatusEnum.pending)], 0.7),
        # any failed → low confidence (failed beats warning and pending)
        ([_record(VerificationStatusEnum.failed)], 0.4),
        ([_record(VerificationStatusEnum.failed), _record(VerificationStatusEnum.passed)], 0.4),
        ([_record(VerificationStatusEnum.failed), _record(VerificationStatusEnum.warning)], 0.4),
        ([_record(VerificationStatusEnum.failed), _record(VerificationStatusEnum.pending)], 0.4),
    ],
)
def test_derive_confidence(
    records: list[RegulatoryVerificationRecord], expected: float | None
) -> None:
    assert _derive_confidence(records) == expected
