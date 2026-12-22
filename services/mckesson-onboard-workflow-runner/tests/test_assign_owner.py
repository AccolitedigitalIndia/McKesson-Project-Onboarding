"""``assign_owner``: asks user-service whether the user may own the case, then has case-service
write the owner. Names no user, or a user who may not, and nothing is written."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.clients.user_service import StaffInTenant
from app.errors import ApiError
from app.runtime.actions.assign import AssignOwner
from app.runtime.actions.base import Context

TENANT = uuid.uuid4()  # the tenant that works the case
ROLE = "onboarding.specialist"


class FakeRepo:
    async def owning_tenant_uid(self, case_uid: uuid.UUID) -> uuid.UUID | None:
        return TENANT


class FakeUsers:
    def __init__(self, staff: StaffInTenant | None) -> None:
        self.staff = staff
        self.asked: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def staff_in_tenant(self, tenant: uuid.UUID, user: uuid.UUID) -> StaffInTenant | None:
        self.asked.append((tenant, user))
        return self.staff


class FakeCases:
    def __init__(self, previous: uuid.UUID | None = None) -> None:
        self.previous = previous
        self.calls: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def set_owner(self, case: uuid.UUID, user: uuid.UUID) -> uuid.UUID | None:
        self.calls.append((case, user))
        return self.previous


def _ctx(users: FakeUsers, cases: FakeCases, data: dict[str, Any]) -> Context:
    return Context(
        repo=FakeRepo(),  # type: ignore[arg-type]
        event=SimpleNamespace(data=data, event_type="x.y"),  # type: ignore[arg-type]
        definition=SimpleNamespace(),  # type: ignore[arg-type]
        clients=SimpleNamespace(users=users, case=cases),  # type: ignore[arg-type]
        case_uid=uuid.uuid4(),
        tenant_uid=uuid.uuid4(),
    )


def _run(ctx: Context) -> Any:
    return AssignOwner(AssignOwner.params_model()).execute(ctx)


GOOD = StaffInTenant(active_internal=True, member=True, roles=[ROLE])


async def test_the_named_user_becomes_the_owner_through_case_service() -> None:
    user = uuid.uuid4()
    users, cases = FakeUsers(GOOD), FakeCases()
    ctx = _ctx(users, cases, {"owner_user_uid": str(user), "owner_role": ROLE})
    await _run(ctx)
    assert users.asked == [(TENANT, user)]  # asked about the user in the tenant of the case
    assert [u for _, u in cases.calls] == [user]


async def test_an_event_without_a_role_needs_only_some_role_in_the_tenant() -> None:
    user = uuid.uuid4()
    cases = FakeCases()
    staff = StaffInTenant(active_internal=True, member=True, roles=["bd.sales_ae"])
    await _run(_ctx(FakeUsers(staff), cases, {"owner_user_uid": str(user)}))
    assert [u for _, u in cases.calls] == [user]


@pytest.mark.parametrize("data", [{}, {"owner_user_uid": "not-a-uuid"}])
async def test_no_user_named_is_a_422_and_nobody_is_asked(data: dict[str, Any]) -> None:
    users, cases = FakeUsers(GOOD), FakeCases()
    with pytest.raises(ApiError) as e:
        await _run(_ctx(users, cases, data))
    assert e.value.status_code == 422 and not cases.calls and not users.asked


@pytest.mark.parametrize(
    "staff",
    [
        None,  # no such user
        StaffInTenant(active_internal=False, member=True, roles=[ROLE]),  # disabled or external
        StaffInTenant(active_internal=True, member=False, roles=[ROLE]),  # another tenant's
        StaffInTenant(active_internal=True, member=True, roles=[]),  # no role at all
    ],
)
async def test_a_user_who_may_not_work_the_case_is_refused_and_nothing_is_written(
    staff: StaffInTenant | None,
) -> None:
    cases = FakeCases()
    ctx = _ctx(FakeUsers(staff), cases, {"owner_user_uid": str(uuid.uuid4())})
    with pytest.raises(ApiError) as e:
        await _run(ctx)
    assert (e.value.status_code, e.value.code) == (422, "owner_not_allowed")
    assert not cases.calls


async def test_a_user_without_the_role_the_task_names_is_refused() -> None:
    cases = FakeCases()
    staff = StaffInTenant(active_internal=True, member=True, roles=["onboarding.team_lead"])
    ctx = _ctx(FakeUsers(staff), cases, {"owner_user_uid": str(uuid.uuid4()), "owner_role": ROLE})
    with pytest.raises(ApiError) as e:
        await _run(ctx)
    assert (e.value.status_code, e.value.code) == (422, "owner_not_allowed")
    assert ROLE in e.value.message and not cases.calls


async def test_the_log_line_names_ids_only_and_the_earlier_owner() -> None:
    from structlog.testing import capture_logs

    user, earlier = uuid.uuid4(), uuid.uuid4()
    ctx = _ctx(FakeUsers(GOOD), FakeCases(previous=earlier), {"owner_user_uid": str(user)})
    with capture_logs() as logs:
        await _run(ctx)
    [line] = [e for e in logs if e["event"] == "case_owner_assignment_sent"]
    assert line["owner_user_uid"] == str(user) and line["previous_owner_user_uid"] == str(earlier)
