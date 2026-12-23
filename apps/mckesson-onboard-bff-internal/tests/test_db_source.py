"""The database case source's mappings, with no database (the SQL is covered in
itests/test_db_case_source.py)."""

from __future__ import annotations

import dataclasses
import uuid
from datetime import UTC, date, datetime

import pytest
from app.cases.acting import set_acting
from app.cases.db_source import (
    ASSIGNABLE_GROUP,
    RELEASE_EVENT,
    SALES_REP_GROUP,
    DbCaseSource,
    _sales_review,
    _status,
    aggregate_staff,
    to_case_record,
)
from app.cases.records import TaskAnswerDef, TaskRecord
from app.cases.rules import is_closed
from app.cases.source import CaseActionRefusedError, CaseNotFoundError
from app.cases.tasks import release_withheld
from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID, SES_TENANT_UID
from shared_api import CaseOutcome, CaseStatus, StaffRole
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
        ("cancelled", CaseStatus.in_progress),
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


# ── the Sales review (Start Onboarding) ────────────────────────────────────────────────────────


def test_a_live_case_with_an_open_sales_review_is_ready_for_review() -> None:
    record = to_case_record(_case_row(awaiting_sales_review=True), TODAY)
    assert record.status is CaseStatus.ready_for_review
    assert record.awaiting_sales_review is True


def test_a_case_with_no_open_sales_review_stays_in_progress() -> None:
    record = to_case_record(_case_row(awaiting_sales_review=False), TODAY)
    assert record.status is CaseStatus.in_progress
    assert record.awaiting_sales_review is False


@pytest.mark.parametrize("raw", ["on_hold", "postponed", "complete", "cancelled"])
def test_only_an_active_case_can_wait_for_the_sales_review(raw: str) -> None:
    record = to_case_record(_case_row(status=raw, awaiting_sales_review=True), TODAY)
    assert record.status is not CaseStatus.ready_for_review
    assert record.awaiting_sales_review is False


def test_the_release_answer_is_found_on_the_sales_task_only() -> None:
    now = datetime(2026, 12, 21, tzinfo=UTC)
    release = TaskAnswerDef("release", "Release", event=RELEASE_EVENT)
    sales = TaskRecord("t1", "c", "Review", SALES_REP_GROUP, "internal", "open", now, "S01", "S01")
    sales = dataclasses.replace(sales, answers=(release,))
    other = dataclasses.replace(sales, id="t2", role="onboarding.team_lead")
    assert _sales_review([other, sales]) == (sales, release)
    assert _sales_review([other]) is None
    assert _sales_review([dataclasses.replace(sales, answers=())]) is None


@pytest.mark.asyncio
async def test_a_release_without_an_acting_person_is_refused() -> None:
    with pytest.raises(CaseActionRefusedError) as raised:
        await DbCaseSource().release(str(uuid.uuid4()), actor_id=str(ALICE))
    assert raised.value.reason == "refused"


@pytest.mark.asyncio
async def test_a_task_answer_for_another_person_than_the_acting_one_is_refused() -> None:
    set_acting(BOB, frozenset())
    with pytest.raises(CaseActionRefusedError) as raised:
        await DbCaseSource().answer_task(
            str(uuid.uuid4()), str(uuid.uuid4()), answer="release", actor_id=str(ALICE)
        )
    assert raised.value.reason == "refused"


def _value(source, label, **kw):
    base = {
        "field_key": label.lower().replace(" ", "_"),
        "label": label,
        "data_type": "text",
        "source": source,
        "source_system": None,
        "value_text": None,
        "value_numeric": None,
        "value_boolean": None,
        "value_json": None,
    }
    return {**base, **kw}


def test_release_review_shows_salesforce_values_and_lookup_answers():
    from app.cases.db_source import build_release_review

    review = build_release_review(
        [
            _value("sales", "Legal name", value_text="Acme Pharmacy"),
            _value("sales", "Estimated drug spend", value_numeric=1500000),
            _value("sales", "Existing customer", value_boolean=False),
            _value(
                "lookup",
                "Npi result",
                field_key="npi_result",
                value_json={"found": True, "system": "npi"},
            ),
            _value(
                "lookup",
                "Hibcc result",
                field_key="hibcc_result",
                value_json={"found": False, "system": "hibcc"},
            ),
        ]
    )
    shown = {f.label: (f.opportunity, f.external) for f in review.fields}
    assert shown["Legal name"] == ("Acme Pharmacy", "Acme Pharmacy")
    assert shown["Estimated drug spend"][0] == "1,500,000"
    assert shown["Existing customer"][0] == "No"
    assert shown["NPI registry"] == ("Submitted", "Submitted")
    assert shown["HIBCC"][1] == "Not found"
    assert [i.field for i in review.issues] == ["HIBCC"]
    assert all(i.settled is None for i in review.issues)


def test_a_cancelled_case_is_closed_and_shows_how_it_ended() -> None:
    record = to_case_record(_case_row(status="cancelled"), TODAY)
    assert record.archived is CaseOutcome.cancelled
    assert is_closed(record)


@pytest.mark.parametrize("raw", ["active", "on_hold", "postponed", "complete"])
def test_only_a_cancelled_case_is_archived_as_cancelled(raw: str) -> None:
    assert to_case_record(_case_row(status=raw), TODAY).archived is None


def test_the_release_is_withheld_until_the_review_task_is_open_whatever_its_step_code() -> None:
    now = datetime(2026, 12, 21, tzinfo=UTC)
    release = TaskAnswerDef("release", "Release", event=RELEASE_EVENT)
    fields = TaskRecord("t1", "c", "Fix", SALES_REP_GROUP, "internal", "open", now, "S01", "S01")
    review = dataclasses.replace(fields, id="t2", title="Review", answers=(release,))
    assert release_withheld([fields]) is True
    assert release_withheld([fields, review]) is False
    assert release_withheld([dataclasses.replace(review, status="done")]) is True
    assert release_withheld([]) is False
