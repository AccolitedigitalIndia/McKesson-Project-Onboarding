"""GET /insights/{customer_id} — B1.3.

Returns the AI-insight items consumed by the customer-facing
AIInsightCard sidebar widget and the internal CustomerReview's
InsightsSection. Both surfaces consume `AIInsightItem[]`; the
generator is fixture-backed for the PoC and will be replaced by
L1.6's live Claude API generator once product confirms the
intended insight semantics.
"""

from __future__ import annotations

from typing import Any

from app.access import require_customer_access
from app.auth import CurrentUser
from app.data import customer_repo
from authz_core import requires_any
from fastapi import APIRouter, HTTPException, Request
from shared_api.schemas import AIInsightItem

router = APIRouter()


_INSIGHTS_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "patel": {
                        "summary": "Patel Ophthalmology — single suggestion insight",
                        "value": [
                            {
                                "id": "insight-patel-1",
                                "customerId": "cust-patel-ophthalmology",
                                "type": "suggestion",
                                "summaryBullets": [
                                    "May be delayed in responses — set clear deadlines",
                                    "Prefers SMS & email over calls",
                                    "Values detailed docs with compliance focus",
                                ],
                                "field": None,
                                "confidence": 0.82,
                                "source": "3 calls, 7 emails",
                            }
                        ],
                    },
                    "no_insights": {
                        "summary": "Known customer with no insights yet",
                        "value": [],
                    },
                }
            }
        }
    },
    404: {"description": "Customer not found"},
}


@router.get(
    "/insights/{customer_id}",
    response_model=list[AIInsightItem],
    responses=_INSIGHTS_RESPONSES,
)
@requires_any("access.send_invitation", "queue.view_own")
async def get_insights(
    customer_id: str, user: CurrentUser, request: Request
) -> list[AIInsightItem]:
    await require_customer_access(customer_id, user, request)
    # 404 on unknown customer mirrors GET /customer/{id} so a typo'd URL
    # surfaces the same error in both places. Known-customer-with-no-insights
    # is a valid state and returns 200 + [].
    if not await customer_repo.exists(customer_id):
        raise HTTPException(status_code=404, detail="Customer not found")
    return await customer_repo.get_insights(customer_id)
