"""Who the approve route lets a lead pick as the owner (`owner_in_pool`), and who the assign_owner
executor accepts: a Provider Solutions or SES lead is refused a McKesson-tenant specialist, a
McKesson lead is not (ADR-0008, `owner_pool_tenants`). No database, no network."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

from mckesson_db.access import tenant_scope
from mckesson_db.constants import (
    PROVIDER_SOLUTIONS_TENANT_UID,
    SES_TENANT_UID,
    SUPER_TENANT_UID,
)

from app.clients.user_service import StaffInTenant
from app.routes.tasks import owner_in_pool
from app.runtime.actions.assign import AssignOwner
from app.runtime.actions.base import Context

ROLE = "onboarding.specialist"
OWNER = uuid.uuid4()
SPECIALIST = StaffInTenant(active_internal=True, member=True, roles=[ROLE])
NOT_HERE = StaffInTenant(active_internal=True, member=False, roles=[])


class Users:
    """user-service's answer per tenant; a tenant not listed: the user is not a member there."""

    def __init__(self, member_of: set[uuid.UUID]) -> None:
        self.member_of = member_of
        self.asked: list[uuid.UUID] = []

    async def staff_in_tenant(self, tenant: uuid.UUID, user: uuid.UUID) -> StaffInTenant | None:
        self.asked.append(tenant)
        return SPECIALIST if tenant in self.member_of else NOT_HERE


async def _holds(users: Users, case_tenant: uuid.UUID, scope_of: list[uuid.UUID]) -> bool:
    found = await owner_in_pool(users, case_tenant, tenant_scope(scope_of), OWNER, ROLE)
    return found is not None and found.may_own(ROLE)


async def test_a_ps_lead_is_refused_a_mckesson_tenant_specialist() -> None:
    users = Users({SUPER_TENANT_UID})
    assert not await _holds(users, PROVIDER_SOLUTIONS_TENANT_UID, [PROVIDER_SOLUTIONS_TENANT_UID])
    assert users.asked == [PROVIDER_SOLUTIONS_TENANT_UID]  # McKesson is never asked about


async def test_an_ses_lead_is_refused_a_mckesson_tenant_specialist() -> None:
    users = Users({SUPER_TENANT_UID})
    assert not await _holds(users, SES_TENANT_UID, [SES_TENANT_UID])
    assert users.asked == [SES_TENANT_UID]


async def test_a_mckesson_lead_may_pick_a_mckesson_tenant_specialist() -> None:
    users = Users({SUPER_TENANT_UID})
    assert await _holds(users, PROVIDER_SOLUTIONS_TENANT_UID, [SUPER_TENANT_UID])
    assert users.asked == [PROVIDER_SOLUTIONS_TENANT_UID, SUPER_TENANT_UID]  # case tenant first


async def test_every_lead_may_pick_a_specialist_of_the_case_tenant() -> None:
    for scope_of in ([PROVIDER_SOLUTIONS_TENANT_UID], [SUPER_TENANT_UID]):
        users = Users({PROVIDER_SOLUTIONS_TENANT_UID})
        assert await _holds(users, PROVIDER_SOLUTIONS_TENANT_UID, scope_of)


# the executor does not know who assigned: it accepts the widest pool, the route narrows it first


class FakeRepo:
    def __init__(self, tenant: uuid.UUID) -> None:
        self.tenant = tenant

    async def owning_tenant_uid(self, case_uid: uuid.UUID) -> uuid.UUID | None:
        return self.tenant


class FakeCases:
    def __init__(self) -> None:
        self.calls: list[uuid.UUID] = []

    async def set_owner(self, case: uuid.UUID, user: uuid.UUID) -> uuid.UUID | None:
        self.calls.append(user)
        return None


def _ctx(users: Users, cases: FakeCases, tenant: uuid.UUID) -> Context:
    data: dict[str, Any] = {"owner_user_uid": str(OWNER), "owner_role": ROLE}
    return Context(
        repo=FakeRepo(tenant),  # type: ignore[arg-type]
        event=SimpleNamespace(data=data, event_type="x.y"),  # type: ignore[arg-type]
        definition=SimpleNamespace(),  # type: ignore[arg-type]
        clients=SimpleNamespace(users=users, case=cases),  # type: ignore[arg-type]
        case_uid=uuid.uuid4(),
        tenant_uid=uuid.uuid4(),
    )


async def test_the_executor_accepts_a_mckesson_tenant_owner() -> None:
    users, cases = Users({SUPER_TENANT_UID}), FakeCases()
    await AssignOwner(AssignOwner.params_model()).execute(
        _ctx(users, cases, PROVIDER_SOLUTIONS_TENANT_UID)
    )
    assert cases.calls == [OWNER]
    assert users.asked == [PROVIDER_SOLUTIONS_TENANT_UID, SUPER_TENANT_UID]
