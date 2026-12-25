from __future__ import annotations

from typing import Annotated, Any

from app.access import require_customer_access, require_super_tenant_staff
from app.auth import CurrentUser
from app.data import customer_repo
from app.workflow import activation, state_machine
from authz_core import requires, requires_any
from fastapi import APIRouter, HTTPException, Path, Request
from shared_api.schemas import CurrentSubmission, CustomerProfile

router = APIRouter()

_PATEL_CUSTOMER_BASE: dict[str, Any] = {
    "id": "cust-patel-ophthalmology",
    "archetype": "independent_pharmacy",
    "businessInfo": {
        "legalName": "Patel Retina Specialists, LLC",
        "dba": "Patel Ophthalmology",
        "specialty": "Ophthalmology - Retina",
        "taxId": "12-3456789",
        "npi": "1234567893",
        "dea": "DE9876543",
        "gln": "1100001234567",
        "hin": None,
        "stateLicenseNumber": "123456",
        "stateLicenseExpiry": "2027-06-30",
        "website": "https://patelretina.example",
        "estimatedAnnualPurchaseUsd": 12_500_000,
    },
    "legalAddress": {
        "line1": "1234 Medical Center Drive",
        "line2": "Suite 200",
        "city": "San Francisco",
        "state": "CA",
        "zip": "94102",
    },
    "shipToAddresses": [
        {
            "line1": "1234 Medical Center Drive",
            "line2": "Suite 200",
            "city": "San Francisco",
            "state": "CA",
            "zip": "94102",
        }
    ],
    "contacts": [
        {
            "role": "primary",
            "firstName": "Amit",
            "lastName": "Patel",
            "title": "Owner & Lead Physician",
            "phone": "+15551234567",
            "email": "dr.patel@patelretina.example",
        }
    ],
    "verifications": [
        {
            "id": "verif-patel-dea",
            "type": "dea",
            "identifier": "DE9876543",
            "status": "passed",
            "source": "dea_broker",
            "issues": [],
            "checkedAt": "2026-04-10T09:14:00Z",
            "details": "Matches Ship-to Address",
        }
    ],
}

# No session yet — fixture-load default. The customer is in the `draft`
# lifecycle from the M1 dashboard's perspective; M1.5 action buttons should
# be hidden because there's no submission to act on.
_PATEL_DRAFT_EXAMPLE: dict[str, Any] = {**_PATEL_CUSTOMER_BASE, "currentSubmission": None}

# Submitted and on a CSR-applied compliance hold — exercises the M1.3 pipeline
# row badge (`status: in_review`) and the M1.5 disable rule (action buttons
# stay enabled until status is `approved` or `rejected`).
_PATEL_IN_REVIEW_EXAMPLE: dict[str, Any] = {
    **_PATEL_CUSTOMER_BASE,
    "currentSubmission": {
        "submissionId": "sub-7f3a2c1d9a82",
        "status": "in_review",
        "currentStage": "compliance_review",
        "submittedAt": "2026-05-05T12:00:30Z",
        "approvedAt": None,
    },
}

# Terminal — CSR has approved. Stages flip to all-complete; M1.5 hides
# action buttons because the lifecycle is closed.
_PATEL_APPROVED_EXAMPLE: dict[str, Any] = {
    **_PATEL_CUSTOMER_BASE,
    "currentSubmission": {
        "submissionId": "sub-7f3a2c1d9a82",
        "status": "approved",
        "currentStage": "activated",
        "submittedAt": "2026-05-05T12:00:30Z",
        "approvedAt": "2026-05-05T12:14:00Z",
    },
}

_CUSTOMER_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "draft_no_session": {
                        "summary": "Patel — no session yet (draft state)",
                        "value": _PATEL_DRAFT_EXAMPLE,
                    },
                    "in_review_compliance_hold": {
                        "summary": "Patel — submitted, CSR placed on compliance hold",
                        "value": _PATEL_IN_REVIEW_EXAMPLE,
                    },
                    "approved": {
                        "summary": "Patel — CSR approved, lifecycle terminal",
                        "value": _PATEL_APPROVED_EXAMPLE,
                    },
                }
            }
        }
    },
    404: {"description": "Customer not found"},
}

_LIST_CUSTOMERS_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "mixed_pipeline": {
                        "summary": ("Pipeline view — one customer in draft, one mid-review"),
                        "value": [_PATEL_DRAFT_EXAMPLE, _PATEL_IN_REVIEW_EXAMPLE],
                    },
                }
            }
        }
    }
}


def _project_current_submission(customer_id: str) -> CurrentSubmission | None:
    """Resolve the active submission for `customer_id` and project it.

    Reads through `state_machine.get_session_for_customer` rather than the
    user-scoped `get()` because /customer{,s} are M1 CSR endpoints — a
    reviewer needs to see the customer's submission regardless of which user
    owns the in-memory session record. Returns None when no session exists
    or the session hasn't been submitted (the customer is in `draft`).
    """
    record = state_machine.get_session_for_customer(customer_id)
    if record is None or record.submission_id is None or record.submitted_at is None:
        return None
    timeline = activation.compute_activation_status(
        submission_id=record.submission_id,
        customer_id=record.customer_id,
        submitted_at=record.submitted_at,
        demo_failure_mode=record.demo_failure_mode,
        approved_at=record.approved_at,
    )
    return CurrentSubmission(
        submission_id=record.submission_id,
        status=state_machine.derive_onboarding_status(record),
        current_stage=timeline.current_stage,
        submitted_at=record.submitted_at.isoformat(),
        approved_at=record.approved_at.isoformat() if record.approved_at else None,
    )


# Unpaginated list — the PoC ships 5 fixtures. Backs M1.3's internal
# pipeline view; filters and pagination land when real data replaces the
# fixture store.
@router.get(
    "/customers",
    response_model=list[CustomerProfile],
    responses=_LIST_CUSTOMERS_RESPONSES,
)
@requires("case.view_cross_team")
async def list_customers(request: Request, user: CurrentUser) -> list[CustomerProfile]:
    await require_super_tenant_staff(request, user)
    customers: list[CustomerProfile] = await customer_repo.list_all()
    return [
        c.model_copy(update={"current_submission": _project_current_submission(c.id)})
        for c in customers
    ]


@router.get(
    "/customer/{customer_id}",
    response_model=CustomerProfile,
    responses=_CUSTOMER_RESPONSES,
)
@requires_any("access.send_invitation", "queue.view_own")
async def get_customer(
    customer_id: Annotated[str, Path(min_length=1, max_length=64)],
    user: CurrentUser,
    request: Request,
) -> CustomerProfile:
    await require_customer_access(customer_id, user, request)
    customer: CustomerProfile | None = await customer_repo.get(customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer.model_copy(
        update={"current_submission": _project_current_submission(customer_id)}
    )
