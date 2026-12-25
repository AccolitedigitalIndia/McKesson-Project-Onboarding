from __future__ import annotations

from typing import Annotated, Any

from app.access import require_customer_access
from app.auth import CurrentUser
from app.data import customer_repo
from app.limiter import limiter
from app.workflows.engine import EngineResult, resolve_for_customer
from authz_core import requires_any
from fastapi import APIRouter, HTTPException, Path, Request, Response
from shared_api.schemas import (
    ArchetypeEnum,
    CustomerProfile,
    RegulatoryVerificationRecord,
    ValidationResponse,
    VerificationStatusEnum,
    VerificationTypeEnum,
)

router = APIRouter()

# Per-archetype regulatory identifier surface — workflow field names paired
# with the verification type emitted by the engine. Only fields the engine
# can reason about (format-validate or detect as missing) appear here.
# Brokered checks like `credit` and `accreditation` go through other code
# paths and survive in the store via their fixture/broker entries.
_ENGINE_REGULATORY_FIELDS: tuple[tuple[str, VerificationTypeEnum], ...] = (
    ("npi", VerificationTypeEnum.npi),
    ("dea", VerificationTypeEnum.dea),
    ("gln", VerificationTypeEnum.gln),
    ("hin", VerificationTypeEnum.hin),
    ("state_license_number", VerificationTypeEnum.state_license),
)


_VALIDATION_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "patel_mostly_passed": {
                        "summary": "Patel Ophthalmology — engine + stored verifications",
                        "value": {
                            "records": [
                                {
                                    "id": "verif-patel-state-license",
                                    "type": "state_license",
                                    "identifier": "123456",
                                    "status": "passed",
                                    "source": "lexisnexis",
                                    "issues": [],
                                    "checkedAt": "2026-04-10T09:12:00Z",
                                    "details": "Validated via LexisNexis",
                                },
                                {
                                    "id": "verif-patel-dea",
                                    "type": "dea",
                                    "identifier": "DE9876543",
                                    "status": "passed",
                                    "source": "dea_broker",
                                    "issues": [],
                                    "checkedAt": "2026-04-10T09:14:00Z",
                                    "details": "Matches Ship-to Address",
                                },
                                {
                                    "id": "verif-patel-hin",
                                    "type": "hin",
                                    "identifier": None,
                                    "status": "warning",
                                    "source": "hibicc",
                                    "issues": ["HIN not provided"],
                                    "checkedAt": "2026-04-10T09:16:00Z",
                                    "details": None,
                                },
                            ],
                            "confidenceScore": 0.7,
                        },
                    }
                }
            }
        }
    },
    404: {"description": "Customer not found"},
}


def _derive_confidence(records: list[RegulatoryVerificationRecord]) -> float | None:
    """Map verification record statuses to a confidence float.

    Floats are aligned with confidence_to_float() in rules/confidence.py so
    the step-1 frontend uses the same scale once B1.5's engine replaces this
    canned path: high→0.9, medium→0.7, low→0.4.
    """
    if not records:
        return None
    if any(r.status == VerificationStatusEnum.failed for r in records):
        return 0.4
    if any(
        r.status in (VerificationStatusEnum.warning, VerificationStatusEnum.pending)
        for r in records
    ):
        return 0.7
    return 0.9


@router.get(
    "/validation/{customer_id}",
    response_model=ValidationResponse,
    responses=_VALIDATION_RESPONSES,
)
@requires_any("access.send_invitation", "queue.view_own")
@limiter.limit("60/minute")  # type: ignore[untyped-decorator]
async def get_validation(
    request: Request,
    response: Response,
    customer_id: Annotated[str, Path(min_length=1, max_length=64)],
    user: CurrentUser,
) -> ValidationResponse:
    """Live verification view: engine output overlaid on stored history, with confidence score.

    Runs the rules engine (B1.5) against the customer's stored profile,
    upserts engine-derived records into the customer store (overwriting
    by `type`), and returns the merged list wrapped with a derived
    confidence score. Historical entries the engine has no opinion on —
    `credit`, `accreditation`, etc. — survive untouched.
    """
    await require_customer_access(customer_id, user, request)
    customer: CustomerProfile | None = await customer_repo.get(customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    engine_result = resolve_for_customer(customer, customer.archetype)
    engine_records = _exceptions_to_verifications(customer, engine_result)
    merged: list[RegulatoryVerificationRecord] = await customer_repo.upsert_verifications(
        customer_id, engine_records
    )
    return ValidationResponse(
        records=merged,
        confidence_score=_derive_confidence(merged),
    )


def _exceptions_to_verifications(
    customer: CustomerProfile, engine_result: EngineResult
) -> list[RegulatoryVerificationRecord]:
    """Project engine *exceptions* onto regulatory verification records.

    The engine isn't a verifier — it doesn't talk to NPPES, GS1, the
    DEA broker, etc. It only does deterministic format and presence
    checks. So records are emitted ONLY when the engine has something
    to complain about; fields the engine looked at and found acceptable
    do not produce a record (whatever the brokers said keeps standing).

    Exception → record mapping:
      missing_required_field → failed (no identifier)
      invalid_format         → failed (identifier echoed)
      data_quality_warning   → warning (identifier echoed)

    Non-regulatory exceptions (`tax_id`, `legal_name`, `address_line_1`,
    contact_*, etc.) are silently dropped here — `RegulatoryVerificationRecord`
    is constrained to `VerificationTypeEnum`, which is regulatory-only.
    Those exceptions still surface via `/save`'s `confidenceScore` (the
    aggregate caps at medium on any missing required field). Surfacing
    them as per-field UI signals is an H1 gap.
    """
    field_values = _identifier_values(customer)
    exceptions_by_field: dict[str, list[str]] = {}
    for exc in engine_result.validation_exceptions:
        if exc.field is not None:
            exceptions_by_field.setdefault(exc.field, []).append(exc.exception_type)

    records: list[RegulatoryVerificationRecord] = []
    for field_name, verification_type in _ENGINE_REGULATORY_FIELDS:
        if field_name not in engine_result.required_fields:
            continue
        exception_types = exceptions_by_field.get(field_name, [])
        state = _exception_record_state(
            engine_result.archetype, field_values.get(field_name), exception_types
        )
        if state is None:
            continue
        status, identifier_out, issues = state
        records.append(
            RegulatoryVerificationRecord(
                id=f"verif-{customer.id}-{field_name}",
                type=verification_type,
                identifier=identifier_out,
                status=status,
                source="workflow_engine",
                issues=issues,
                checked_at=None,
                details=None,
            )
        )
    return records


def _identifier_values(customer: CustomerProfile) -> dict[str, str | None]:
    bi = customer.business_info
    return {
        "npi": bi.npi,
        "dea": bi.dea,
        "gln": bi.gln,
        "hin": bi.hin,
        "state_license_number": bi.state_license_number,
    }


def _exception_record_state(
    archetype: ArchetypeEnum, identifier: str | None, exception_types: list[str]
) -> tuple[VerificationStatusEnum, str | None, list[str]] | None:
    """Map engine exception types into a (status, identifier, issues) tuple.

    Returns None when the engine has no exception for this field — the
    caller skips emission so prior broker records survive unchanged.
    Precedence among exception types mirrors the engine's own:
    missing > invalid_format > data_quality_warning.
    """
    if "missing_required_field" in exception_types:
        return (
            VerificationStatusEnum.failed,
            None,
            [f"Required for archetype {archetype.value}"],
        )
    if "invalid_format" in exception_types:
        return (
            VerificationStatusEnum.failed,
            identifier,
            ["Format does not match the expected pattern"],
        )
    if "data_quality_warning" in exception_types:
        return (
            VerificationStatusEnum.warning,
            identifier,
            ["Value parsed but flagged for reviewer confirmation"],
        )
    return None
