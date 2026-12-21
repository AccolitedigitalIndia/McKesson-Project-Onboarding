"""The database case source's mappings, with no database (the SQL is covered in
itests/test_db_case_source.py)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

import pytest
from app.cases.db_source import (
    ASSIGNABLE_GROUP,
    SALES_REP_GROUP,
    DbCaseSource,
    _status,
    aggregate_staff,
    to_case_record,
)
from app.cases.source import CaseActionRefusedError, CaseNotFoundError
from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID, SES_TENANT_UID
from shared_api import CaseStatus, StaffRole
from structlog.testing import capture_logs

ALICE = uuid.UUID("00000000-0000-0000-0000-00000000a11c")
BOB = uuid.UUID("00000000-0000-0000-0000-000000000b0b")
TODAY = date(2026, 12, 18)


def _row(uid: uuid.UUID, group: str, tenant: uuid.UUID, email: str = "alice@mck.com") -> dict:
    return {
        "uid": uid,
        "display_name": email.split("@")[0],
        "email": email,
        "group_name": group,
        "tenant_uid": tenant,
    }


def _case_row(**overrides: object) -> dict:
    row = {
        "uid": uuid.UUID("00000000-0000-0000-0000-00000000ca5e"),
        "opportunity_id": "OPP-1",
        "status": "active",
        "started_at": datetime(2026, 12, 10, 15, 0, tzinfo=UTC),
        "owner_user_uid": None,
        "created_by": BOB,
        "owning_tenant_uid": PROVIDER_SOLUTIONS_TENANT_UID,
        "practice": "Patel Ophthalmology",
        "created_by_is_rep": True,
    }
    return {**row, **overrides}


def test_the_groups_the_source_relies_on_are_staff_roles() -> None:
    """A rename of a StaffRole would otherwise make every assign fail with unknown_assignee."""
    assert StaffRole(ASSIGNABLE_GROUP) is StaffRole.onboarding_specialist
    assert StaffRole(SALES_REP_GROUP) is StaffRole.bd_sales_ae


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("active", CaseStatus.in_progress),
        ("on_hold", CaseStatus.in_progress),
        ("postponed", CaseStatus.in_progress),
        ("complete", CaseStatus.complete),
        ("cancelled", CaseStatus.declined),
    ],
)
def test_status_mapping(raw: str, expected: CaseStatus) -> None:
    assert _status(raw) is expected


def test_a_specialist_in_two_tenants_is_assignable_in_both_whatever_the_row_order() -> None:
    rows = [
        _row(ALICE, StaffRole.onboarding_team_lead.value, SES_TENANT_UID),
        _row(ALICE, ASSIGNABLE_GROUP, PROVIDER_SOLUTIONS_TENANT_UID),
        _row(ALICE, ASSIGNABLE_GROUP, SES_TENANT_UID),
    ]
    for ordered in (rows, list(reversed(rows))):
        [alice] = aggregate_staff(ordered)
        assert alice.assignable_in(PROVIDER_SOLUTIONS_TENANT_UID)
        assert alice.assignable_in(SES_TENANT_UID)
        assert set(alice.roles) == {StaffRole.onboarding_team_lead, StaffRole.onboarding_specialist}
        assert alice.tenant_uid == min(PROVIDER_SOLUTIONS_TENANT_UID, SES_TENANT_UID)


def test_a_specialist_is_offered_only_where_they_hold_the_specialist_group() -> None:
    """Alice is a specialist in Provider Solutions and something else in SES: whichever row comes
    first, she is offered for Provider Solutions cases and not for SES cases."""
    rows = [
        _row(ALICE, StaffRole.credit_specialist.value, SES_TENANT_UID),
        _row(ALICE, ASSIGNABLE_GROUP, PROVIDER_SOLUTIONS_TENANT_UID),
    ]
    for ordered in (rows, list(reversed(rows))):
        [alice] = aggregate_staff(ordered)
        assert alice.tenant_uid == PROVIDER_SOLUTIONS_TENANT_UID
        assert alice.assignable_in(PROVIDER_SOLUTIONS_TENANT_UID)
        assert not alice.assignable_in(SES_TENANT_UID)


def test_staff_are_one_record_per_person_in_a_stable_order() -> None:
    rows = [
        _row(BOB, StaffRole.bd_sales_ae.value, PROVIDER_SOLUTIONS_TENANT_UID, "bob@mck.com"),
        _row(ALICE, ASSIGNABLE_GROUP, PROVIDER_SOLUTIONS_TENANT_UID),
        _row(BOB, "not.a.staff.role", PROVIDER_SOLUTIONS_TENANT_UID, "bob@mck.com"),
    ]
    staff = aggregate_staff(rows)
    assert [s.id for s in staff] == [str(ALICE), str(BOB)]
    assert staff[1].roles == (StaffRole.bd_sales_ae,)
    # Not a specialist anywhere: no assignable tenants of its own.
    assert staff[1].assignable_tenant_uids == frozenset()


def test_a_case_row_maps_to_a_record_with_neutral_values() -> None:
    record = to_case_record(_case_row(), TODAY)
    assert record.status is CaseStatus.in_progress
    assert record.sales_rep_id == str(BOB)
    assert record.go_live is None
    assert record.days_in_queue == 8
    assert record.owner_id is None
    assert record.tenant_uid == PROVIDER_SOLUTIONS_TENANT_UID


def test_a_person_is_in_scope_by_every_tenant_they_belong_to() -> None:
    [alice] = aggregate_staff(
        [
            _row(ALICE, ASSIGNABLE_GROUP, PROVIDER_SOLUTIONS_TENANT_UID),
            _row(ALICE, StaffRole.credit_specialist.value, SES_TENANT_UID),
        ]
    )
    assert alice.member_tenant_uids() == {PROVIDER_SOLUTIONS_TENANT_UID, SES_TENANT_UID}


def test_the_rep_is_unknown_when_the_creator_is_not_a_sales_ae() -> None:
    """A case the workflow engine or a service user created has no rep, not their uuid."""
    assert to_case_record(_case_row(created_by_is_rep=False), TODAY).sales_rep_id is None


async def test_no_sync_time_is_claimed() -> None:
    assert await DbCaseSource().last_synced_at() is None


async def test_a_malformed_case_id_is_logged_and_not_found() -> None:
    with capture_logs() as logs, pytest.raises(CaseNotFoundError):
        await DbCaseSource().assign_owner("not-a-uuid", str(ALICE), actor_id=str(BOB))
    [line] = [e for e in logs if e["event"] == "case_assign_refused"]
    assert line["reason"] == "invalid_id"
    assert "duration_ms" in line


@pytest.mark.parametrize(
    ("owner", "actor", "reason"),
    [("nobody", str(BOB), "unknown_assignee"), (str(ALICE), "nobody", "refused")],
)
async def test_a_malformed_owner_or_actor_is_logged_and_refused(
    owner: str, actor: str, reason: str
) -> None:
    case_id = str(uuid.uuid4())
    with capture_logs() as logs, pytest.raises(CaseActionRefusedError) as refused:
        await DbCaseSource().assign_owner(case_id, owner, actor_id=actor)
    assert refused.value.reason == reason
    assert [e["reason"] for e in logs if e["event"] == "case_assign_refused"] == [reason]
