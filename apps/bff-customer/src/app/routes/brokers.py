"""Third-party broker simulation (DEA / accreditation / credit).

PoC behavior summary — the canonical reference is each operation's
`description=` block (rendered into /docs and openapi.json):

    Identifier sentinels force a non-happy state. Real fixture identifiers
    return canonical canned responses. Anything else returns a generic
    positive response.

B1.5 will integrate broker calls into the hybrid rules engine; B1.4 just
exposes the primitives.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app import debug_controls
from app.access import require_customer_access
from app.auth import AuthContext, CurrentUser
from app.data.fixtures import load_customers
from app.logging import get_logger
from authz_core import requires
from fastapi import APIRouter, HTTPException, Path
from shared_api.schemas import (
    AccreditationLookupResponse,
    AccreditationLookupStatusEnum,
    CreditLookupResponse,
    CreditLookupStatusEnum,
    CustomerProfile,
    DeaLookupResponse,
    DeaLookupStatusEnum,
)

log = get_logger(__name__)

router = APIRouter()

_BROKER_SOURCE_DEA = "dea_broker"
_BROKER_SOURCE_ACCREDITATION = "urac_broker"
_BROKER_SOURCE_CREDIT = "credit_broker"

# Sentinel literals — exact-match, case-sensitive. See operation
# descriptions for the demo cheatsheet rendered in /docs. Retained
# alongside B1.7's /debug/controls override layer: sentinels are the
# zero-config path for fixture-driven demos and tests; the override is
# the facilitator's mid-demo switch (and can suppress sentinel matches
# by setting the per-broker status to a happy value).
_DEA_SENTINELS: dict[str, DeaLookupStatusEnum] = {
    "XP9999999": DeaLookupStatusEnum.expired,
    "NF9999999": DeaLookupStatusEnum.not_found,
    "IN9999999": DeaLookupStatusEnum.invalid,
}

_NPI_SENTINELS: dict[str, AccreditationLookupStatusEnum] = {
    "9999999990": AccreditationLookupStatusEnum.expired,
    "9999999991": AccreditationLookupStatusEnum.not_found,
    "9999999992": AccreditationLookupStatusEnum.inactive,
}

_TAX_ID_SENTINELS: dict[str, tuple[CreditLookupStatusEnum, str | None]] = {
    "99-9999990": (CreditLookupStatusEnum.poor, "C"),
    "99-9999991": (CreditLookupStatusEnum.not_found, None),
    "99-9999992": (CreditLookupStatusEnum.watch, "B"),
}

# Demo metadata applied when /debug/controls forces a status. Failure
# statuses get an explicit expiry (where meaningful); the happy variants
# match the existing generic-fallback shapes.
_DEA_OVERRIDE_META: dict[DeaLookupStatusEnum, tuple[str | None, str | None]] = {
    DeaLookupStatusEnum.valid: ("Demo Override Registrant", "2028-01-31"),
    DeaLookupStatusEnum.expired: ("Demo Override - Expired", "2024-12-31"),
    DeaLookupStatusEnum.not_found: (None, None),
    DeaLookupStatusEnum.invalid: (None, None),
}

_ACCRED_OVERRIDE_META: dict[AccreditationLookupStatusEnum, tuple[str | None, str | None]] = {
    AccreditationLookupStatusEnum.active: ("URAC", "2028-06-30"),
    AccreditationLookupStatusEnum.inactive: (None, None),
    AccreditationLookupStatusEnum.expired: (None, "2024-09-30"),
    AccreditationLookupStatusEnum.not_found: (None, None),
}

_CREDIT_OVERRIDE_META: dict[CreditLookupStatusEnum, str | None] = {
    CreditLookupStatusEnum.good: "A",
    CreditLookupStatusEnum.watch: "B",
    CreditLookupStatusEnum.poor: "C",
    CreditLookupStatusEnum.not_found: None,
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _find_customer_by_dea(value: str) -> CustomerProfile | None:
    for c in load_customers():
        if c.business_info.dea == value:
            return c
    return None


def _find_customer_by_npi(value: str) -> CustomerProfile | None:
    for c in load_customers():
        if c.business_info.npi == value:
            return c
    return None


def _find_customer_by_tax_id(value: str) -> CustomerProfile | None:
    for c in load_customers():
        if c.business_info.tax_id == value:
            return c
    return None


async def _visible_to(
    customer: CustomerProfile | None, user: AuthContext
) -> CustomerProfile | None:
    """The customer behind an identifier, only if this caller may see it.

    A lookup must not reveal another customer's data (their legal name) to anyone who knows an
    identifier of theirs: for a customer that is not the caller's own, the answer is the same as
    for an identifier nobody holds. Staff and the unscoped fixture mode see every customer
    (`require_customer_access` decides, so the rule lives in one place).
    """
    if customer is None:
        return None
    try:
        await require_customer_access(customer.id, user)
    except HTTPException:
        return None
    return customer


_DEA_DEMO_DESCRIPTION = """
Looks up a DEA registration. Returns `valid` for unknown identifiers,
canonical canned data for fixture customers (e.g. Patel `DE9876543`).

> **PoC demo paths**
>
> Sentinel identifiers (zero-config, baked into fixtures):
>
> | Sentinel | Forces |
> | --- | --- |
> | `XP9999999` | `expired` |
> | `NF9999999` | `not_found` |
> | `IN9999999` | `invalid` |
>
> Facilitators can also flip `deaStatus` via `PUT /debug/controls` to
> force any status (including `valid` to suppress sentinel matches).
"""

_DEA_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "valid_patel": {
                        "summary": "Patel Ophthalmology — fixture happy path",
                        "value": {
                            "licenseNumber": "DE9876543",
                            "status": "valid",
                            "registrantName": "Patel Retina Specialists, LLC",
                            "expiresOn": "2027-06-30",
                            "source": _BROKER_SOURCE_DEA,
                            "checkedAt": "2026-04-10T09:14:00Z",
                        },
                    },
                    "expired_sentinel": {
                        "summary": "XP9999999 sentinel forces expired",
                        "value": {
                            "licenseNumber": "XP9999999",
                            "status": "expired",
                            "registrantName": "Demo Sentinel - Expired",
                            "expiresOn": "2024-12-31",
                            "source": _BROKER_SOURCE_DEA,
                            "checkedAt": "2026-05-05T12:00:00Z",
                        },
                    },
                }
            }
        }
    },
    422: {
        "description": "license_number failed path validation",
        "content": {
            "application/json": {
                "example": {
                    "detail": [
                        {
                            "type": "string_too_long",
                            "loc": ["path", "license_number"],
                            "msg": "String should have at most 64 characters",
                            "input": "X" * 65,
                            "ctx": {"max_length": 64},
                        }
                    ]
                }
            }
        },
    },
}


@router.get(
    "/brokers/dea/{license_number}",
    response_model=DeaLookupResponse,
    description=_DEA_DEMO_DESCRIPTION,
    responses=_DEA_RESPONSES,
)
@requires("wizard.access")
async def broker_dea(
    user: CurrentUser,
    license_number: str = Path(..., min_length=1, max_length=64),
) -> DeaLookupResponse:
    override = debug_controls.get_broker_override("dea")
    if isinstance(override, DeaLookupStatusEnum):
        registrant, expires = _DEA_OVERRIDE_META[override]
        result = DeaLookupResponse(
            license_number=license_number,
            status=override,
            registrant_name=registrant,
            expires_on=expires,
            source=_BROKER_SOURCE_DEA,
            checked_at=_now_iso(),
        )
        log.info(
            "broker_dea_lookup",
            license_number=license_number,
            status=result.status.value,
            path="override",
            user_id=user.user_id,
        )
        return result
    if license_number in _DEA_SENTINELS:
        path = "sentinel"
        status = _DEA_SENTINELS[license_number]
        result = DeaLookupResponse(
            license_number=license_number,
            status=status,
            registrant_name=(
                "Demo Sentinel - Expired" if status == DeaLookupStatusEnum.expired else None
            ),
            expires_on="2024-12-31" if status == DeaLookupStatusEnum.expired else None,
            source=_BROKER_SOURCE_DEA,
            checked_at=_now_iso(),
        )
    else:
        customer = await _visible_to(_find_customer_by_dea(license_number), user)
        if customer is not None:
            path = "fixture"
            result = DeaLookupResponse(
                license_number=license_number,
                status=DeaLookupStatusEnum.valid,
                registrant_name=customer.business_info.legal_name,
                expires_on="2027-06-30",
                source=_BROKER_SOURCE_DEA,
                checked_at=_now_iso(),
            )
        else:
            path = "generic"
            result = DeaLookupResponse(
                license_number=license_number,
                status=DeaLookupStatusEnum.valid,
                registrant_name="Generic Demo Registrant",
                expires_on="2028-01-31",
                source=_BROKER_SOURCE_DEA,
                checked_at=_now_iso(),
            )

    log.info(
        "broker_dea_lookup",
        license_number=license_number,
        status=result.status.value,
        path=path,
        user_id=user.user_id,
    )
    return result


_ACCREDITATION_DEMO_DESCRIPTION = """
Looks up accreditation status by NPI. Returns `active` for unknown
identifiers, canonical canned data for fixture customers.

> **PoC demo paths**
>
> Sentinel identifiers (zero-config, baked into fixtures):
>
> | Sentinel | Forces |
> | --- | --- |
> | `9999999990` | `expired` |
> | `9999999991` | `not_found` |
> | `9999999992` | `inactive` |
>
> Facilitators can also flip `accreditationStatus` via
> `PUT /debug/controls` to force any status.
"""

_ACCREDITATION_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "active_patel": {
                        "summary": "Patel NPI — fixture happy path",
                        "value": {
                            "npi": "1234567893",
                            "status": "active",
                            "accreditingBody": "URAC",
                            "expiresOn": "2027-12-31",
                            "source": _BROKER_SOURCE_ACCREDITATION,
                            "checkedAt": "2026-04-10T09:15:00Z",
                        },
                    },
                    "expired_sentinel": {
                        "summary": "9999999990 sentinel forces expired",
                        "value": {
                            "npi": "9999999990",
                            "status": "expired",
                            "accreditingBody": None,
                            "expiresOn": "2024-09-30",
                            "source": _BROKER_SOURCE_ACCREDITATION,
                            "checkedAt": "2026-05-05T12:00:00Z",
                        },
                    },
                }
            }
        }
    },
    422: {
        "description": "npi failed path validation",
        "content": {
            "application/json": {
                "example": {
                    "detail": [
                        {
                            "type": "string_too_long",
                            "loc": ["path", "npi"],
                            "msg": "String should have at most 32 characters",
                            "input": "9" * 33,
                            "ctx": {"max_length": 32},
                        }
                    ]
                }
            }
        },
    },
}


@router.get(
    "/brokers/accreditation/{npi}",
    response_model=AccreditationLookupResponse,
    description=_ACCREDITATION_DEMO_DESCRIPTION,
    responses=_ACCREDITATION_RESPONSES,
)
@requires("wizard.access")
async def broker_accreditation(
    user: CurrentUser,
    npi: str = Path(..., min_length=1, max_length=32),
) -> AccreditationLookupResponse:
    override = debug_controls.get_broker_override("accreditation")
    if isinstance(override, AccreditationLookupStatusEnum):
        body, expires = _ACCRED_OVERRIDE_META[override]
        result = AccreditationLookupResponse(
            npi=npi,
            status=override,
            accrediting_body=body,
            expires_on=expires,
            source=_BROKER_SOURCE_ACCREDITATION,
            checked_at=_now_iso(),
        )
        log.info(
            "broker_accreditation_lookup",
            npi=npi,
            status=result.status.value,
            path="override",
            user_id=user.user_id,
        )
        return result
    if npi in _NPI_SENTINELS:
        path = "sentinel"
        status = _NPI_SENTINELS[npi]
        result = AccreditationLookupResponse(
            npi=npi,
            status=status,
            accrediting_body=None,
            expires_on=("2024-09-30" if status == AccreditationLookupStatusEnum.expired else None),
            source=_BROKER_SOURCE_ACCREDITATION,
            checked_at=_now_iso(),
        )
    else:
        customer = await _visible_to(_find_customer_by_npi(npi), user)
        if customer is not None:
            path = "fixture"
            result = AccreditationLookupResponse(
                npi=npi,
                status=AccreditationLookupStatusEnum.active,
                accrediting_body="URAC",
                expires_on="2027-12-31",
                source=_BROKER_SOURCE_ACCREDITATION,
                checked_at=_now_iso(),
            )
        else:
            path = "generic"
            result = AccreditationLookupResponse(
                npi=npi,
                status=AccreditationLookupStatusEnum.active,
                accrediting_body="URAC",
                expires_on="2028-06-30",
                source=_BROKER_SOURCE_ACCREDITATION,
                checked_at=_now_iso(),
            )

    log.info(
        "broker_accreditation_lookup",
        npi=npi,
        status=result.status.value,
        path=path,
        user_id=user.user_id,
    )
    return result


_CREDIT_DEMO_DESCRIPTION = """
Looks up credit status by tax ID (EIN). Returns `good` for unknown
identifiers, canonical canned data for fixture customers.

> **PoC demo paths**
>
> Sentinel identifiers (zero-config, baked into fixtures):
>
> | Sentinel | Forces | Score band |
> | --- | --- | --- |
> | `99-9999990` | `poor` | `C` |
> | `99-9999991` | `not_found` | — |
> | `99-9999992` | `watch` | `B` |
>
> Facilitators can also flip `creditStatus` via `PUT /debug/controls`
> to force any status.
"""

_CREDIT_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "good_patel": {
                        "summary": "Patel tax ID — fixture happy path",
                        "value": {
                            "taxId": "12-3456789",
                            "status": "good",
                            "scoreBand": "A",
                            "source": _BROKER_SOURCE_CREDIT,
                            "checkedAt": "2026-04-10T09:16:00Z",
                        },
                    },
                    "poor_sentinel": {
                        "summary": "99-9999990 sentinel forces poor / band C",
                        "value": {
                            "taxId": "99-9999990",
                            "status": "poor",
                            "scoreBand": "C",
                            "source": _BROKER_SOURCE_CREDIT,
                            "checkedAt": "2026-05-05T12:00:00Z",
                        },
                    },
                }
            }
        }
    },
    422: {
        "description": "tax_id failed path validation",
        "content": {
            "application/json": {
                "example": {
                    "detail": [
                        {
                            "type": "string_too_long",
                            "loc": ["path", "tax_id"],
                            "msg": "String should have at most 32 characters",
                            "input": "9" * 33,
                            "ctx": {"max_length": 32},
                        }
                    ]
                }
            }
        },
    },
}


@router.get(
    "/brokers/credit/{tax_id}",
    response_model=CreditLookupResponse,
    description=_CREDIT_DEMO_DESCRIPTION,
    responses=_CREDIT_RESPONSES,
)
@requires("wizard.access")
async def broker_credit(
    user: CurrentUser,
    tax_id: str = Path(..., min_length=1, max_length=32),
) -> CreditLookupResponse:
    override = debug_controls.get_broker_override("credit")
    if isinstance(override, CreditLookupStatusEnum):
        result = CreditLookupResponse(
            tax_id=tax_id,
            status=override,
            score_band=_CREDIT_OVERRIDE_META[override],
            source=_BROKER_SOURCE_CREDIT,
            checked_at=_now_iso(),
        )
        log.info(
            "broker_credit_lookup",
            tax_id=tax_id,
            status=result.status.value,
            path="override",
            user_id=user.user_id,
        )
        return result
    if tax_id in _TAX_ID_SENTINELS:
        path = "sentinel"
        status, score_band = _TAX_ID_SENTINELS[tax_id]
        result = CreditLookupResponse(
            tax_id=tax_id,
            status=status,
            score_band=score_band,
            source=_BROKER_SOURCE_CREDIT,
            checked_at=_now_iso(),
        )
    else:
        # Fixture and generic fallbacks intentionally return the same shape —
        # credit has no equivalent of DEA's `registrant_name` to differentiate
        # them. Don't add a discriminating field here without updating both.
        customer = await _visible_to(_find_customer_by_tax_id(tax_id), user)
        path = "fixture" if customer is not None else "generic"
        result = CreditLookupResponse(
            tax_id=tax_id,
            status=CreditLookupStatusEnum.good,
            score_band="A",
            source=_BROKER_SOURCE_CREDIT,
            checked_at=_now_iso(),
        )

    log.info(
        "broker_credit_lookup",
        tax_id=tax_id,
        status=result.status.value,
        path=path,
        user_id=user.user_id,
    )
    return result
