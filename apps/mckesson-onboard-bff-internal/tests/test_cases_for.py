"""`cases_for`: the runner's visible-case set narrows every role's cases the same way, except a
role decided by the sales rep (no network, no database: a mock source with a visible set)."""

from __future__ import annotations

import uuid
from collections.abc import Collection

import pytest
from app.cases.mock_source import MockCaseSource
from app.cases.rules import REP_ROLES
from app.deps import StaffContext
from app.routes.queue import cases_for
from mckesson_db.access import TenantInfo
from mckesson_db.constants import INTERNAL_TENANT_UID
from shared_api import StaffRole
from testing.staff_client import TODAY


class _VisibleSource(MockCaseSource):
    """A mock whose runner answers with a fixed set (`None`: no task rules, like the mock)."""

    def __init__(self, visible: Collection[str] | None) -> None:
        super().__init__(today=TODAY)
        self._visible = visible
        self.asked = 0
        self.asked_about: list[str | None] = []

    async def visible_case_ids(self, case_id: str | None = None) -> Collection[str] | None:
        self.asked += 1
        self.asked_about.append(case_id)
        return self._visible


def _staff() -> StaffContext:
    return StaffContext(
        user_uid=uuid.uuid4(),
        email="someone@example.test",
        name="Someone",
        groups=(),
        permissions=(),
        tenants=(TenantInfo(uid=INTERNAL_TENANT_UID, code="MCK", name="McKesson"),),
    )


async def _all_ids(source: MockCaseSource, staff: StaffContext) -> set[str]:
    return {c.id for c in await source.cases(staff.scope)}


@pytest.mark.asyncio
async def test_a_task_role_keeps_only_the_cases_the_runner_lists() -> None:
    staff = _staff()
    everything = await _all_ids(MockCaseSource(today=TODAY), staff)
    keep = {sorted(everything)[0]}
    source = _VisibleSource(keep)

    cases = await cases_for(staff, source, [StaffRole.credit_specialist])

    assert {c.id for c in cases[StaffRole.credit_specialist]} == keep


@pytest.mark.asyncio
async def test_an_empty_visible_set_is_no_cases_never_no_filter() -> None:
    cases = await cases_for(_staff(), _VisibleSource(frozenset()), [StaffRole.mdm_specialist])
    assert cases[StaffRole.mdm_specialist] == []


@pytest.mark.asyncio
async def test_the_sales_ae_is_not_narrowed_by_the_runner_set() -> None:
    staff = _staff()
    everything = await _all_ids(MockCaseSource(today=TODAY), staff)
    source = _VisibleSource(frozenset())  # the runner lists no case for them

    cases = await cases_for(staff, source, [StaffRole.bd_sales_ae])

    assert StaffRole.bd_sales_ae in REP_ROLES
    assert {c.id for c in cases[StaffRole.bd_sales_ae]} == everything
    assert source.asked == 0  # a rep-only caller never asks the runner


@pytest.mark.asyncio
async def test_a_source_with_no_task_rules_keeps_every_case() -> None:
    staff = _staff()
    everything = await _all_ids(MockCaseSource(today=TODAY), staff)
    cases = await cases_for(staff, _VisibleSource(None), [StaffRole.credit_specialist])
    assert {c.id for c in cases[StaffRole.credit_specialist]} == everything


@pytest.mark.asyncio
async def test_the_runner_is_asked_once_for_several_roles() -> None:
    source = _VisibleSource(frozenset())
    await cases_for(_staff(), source, [StaffRole.credit_specialist, StaffRole.gpo_specialist])
    assert source.asked == 1


@pytest.mark.asyncio
async def test_a_by_id_path_asks_the_runner_about_that_one_case() -> None:
    source = _VisibleSource(frozenset())
    await cases_for(_staff(), source, [StaffRole.credit_specialist], only="c01")
    assert source.asked_about == ["c01"]
