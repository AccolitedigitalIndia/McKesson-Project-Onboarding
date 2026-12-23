"""Who is a case's sales rep, for the Start Onboarding tab and the release (no database)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from app.cases.db_source import aggregate_staff, to_case_record
from app.cases.detail import attention, notices
from app.cases.records import CaseRecord, StaffRecord
from app.cases.rules import QueueTab, allowed_actions, is_sales_rep, tab_cases
from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID
from shared_api import CaseAction, StaffRole

TODAY = date(2026, 12, 21)
SALES_UID = uuid.UUID("00000000-0000-0000-0000-00000000a5a1")
OTHER_UID = uuid.UUID("00000000-0000-0000-0000-00000000a5a2")


def _me(uid: uuid.UUID = SALES_UID) -> StaffRecord:
    return aggregate_staff(
        [
            {
                "uid": uid,
                "display_name": "Sales",
                "email": "sales@mck.com",
                "group_name": StaffRole.bd_sales_ae.value,
                "tenant_uid": PROVIDER_SOLUTIONS_TENANT_UID,
            }
        ]
    )[0]


def _case(
    *, awaiting: bool, rep_known: bool = False, sales_task: bool = False, status: str = "active"
) -> CaseRecord:
    return to_case_record(
        {
            "uid": uuid.uuid4(),
            "opportunity_id": "OPP-1",
            "status": status,
            "started_at": datetime(2026, 12, 20, tzinfo=UTC),
            "owner_user_uid": None,
            "created_by": OTHER_UID,
            "owning_tenant_uid": PROVIDER_SOLUTIONS_TENANT_UID,
            "practice": "Sales Test Pharmacy",
            "created_by_is_rep": rep_known,
            "awaiting_sales_review": awaiting,
            "sales_task_open": sales_task,
        },
        TODAY,
    )


def test_a_case_with_no_known_rep_that_waits_for_the_review_is_every_sales_aes() -> None:
    case = _case(awaiting=True)
    assert case.sales_rep_id is None
    assert is_sales_rep(case, _me())
    assert tab_cases(QueueTab.start_onboarding, [case], _me()) == [case]
    assert allowed_actions(case, StaffRole.bd_sales_ae, _me()) == [CaseAction.release]


def test_a_case_with_another_open_sales_task_is_every_sales_aes_but_cannot_be_released() -> None:
    # e.g. the mandatory-fields task: Sales opens it and answers; nothing to release yet
    case = _case(awaiting=False, sales_task=True)
    assert is_sales_rep(case, _me())
    assert allowed_actions(case, StaffRole.bd_sales_ae, _me()) == []


def test_a_case_that_does_not_wait_for_sales_is_nobodys() -> None:
    case = _case(awaiting=False)
    assert not is_sales_rep(case, _me())
    assert tab_cases(QueueTab.start_onboarding, [case], _me()) == []
    assert allowed_actions(case, StaffRole.bd_sales_ae, _me()) == []


def test_a_known_rep_is_still_the_only_one() -> None:
    case = _case(awaiting=True, rep_known=True)
    assert case.sales_rep_id == str(OTHER_UID)
    assert not is_sales_rep(case, _me())
    assert is_sales_rep(case, _me(OTHER_UID))


def test_a_cancelled_case_shows_sales_only_the_cancellation_not_a_credit_decline() -> None:
    case = _case(awaiting=False, status="cancelled")
    titles = [n.title for n in notices(case, StaffRole.bd_sales_ae, _me(), "Owner")]
    assert titles == ["This onboarding was cancelled"]
    assert attention(case, StaffRole.bd_sales_ae, "Owner", mine=True) == []
