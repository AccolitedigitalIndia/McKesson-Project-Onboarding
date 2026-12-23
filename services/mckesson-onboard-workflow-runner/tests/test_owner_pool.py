"""``staff_in_pool``: who may own a case is looked up in the case's own tenant first, then in the
rest of the pool (the McKesson tenant, for a McKesson Team Lead's pick)."""

from __future__ import annotations

import uuid

from app.clients.user_service import StaffInTenant, staff_in_pool

CASE_TENANT = uuid.uuid4()
MCKESSON = uuid.uuid4()
USER = uuid.uuid4()
ROLE = "onboarding.specialist"
POOL = [CASE_TENANT, MCKESSON]  # the case's tenant first


class Users:
    """user-service's answer per tenant (a tenant not listed: the user is not a member)."""

    def __init__(self, by_tenant: dict[uuid.UUID, StaffInTenant | None], missing: bool = False):
        self.by_tenant = by_tenant
        self.missing = missing
        self.asked: list[uuid.UUID] = []

    async def staff_in_tenant(self, tenant: uuid.UUID, user: uuid.UUID) -> StaffInTenant | None:
        self.asked.append(tenant)
        if self.missing:
            return None
        return self.by_tenant.get(tenant, StaffInTenant(True, False, []))


def _specialist() -> StaffInTenant:
    return StaffInTenant(active_internal=True, member=True, roles=[ROLE])


async def test_a_member_of_the_case_tenant_is_found_without_asking_further() -> None:
    users = Users({CASE_TENANT: _specialist()})
    found = await staff_in_pool(users, POOL, USER, ROLE)  # type: ignore[arg-type]
    assert found is not None and found.may_own(ROLE)
    assert users.asked == [CASE_TENANT]


async def test_a_mckesson_tenant_member_qualifies_when_the_case_tenant_lacks_them() -> None:
    users = Users({MCKESSON: _specialist()})
    found = await staff_in_pool(users, POOL, USER, ROLE)  # type: ignore[arg-type]
    assert found is not None and found.may_own(ROLE)
    assert users.asked == [CASE_TENANT, MCKESSON]


async def test_a_user_in_neither_tenant_does_not_qualify() -> None:
    users = Users({})
    found = await staff_in_pool(users, POOL, USER, ROLE)  # type: ignore[arg-type]
    assert found is None or not found.may_own(ROLE)


async def test_the_wrong_role_is_told_apart_from_not_being_staff_here() -> None:
    other = StaffInTenant(active_internal=True, member=True, roles=["credit.specialist"])
    users = Users({CASE_TENANT: other})
    found = await staff_in_pool(users, POOL, USER, ROLE)  # type: ignore[arg-type]
    # active staff in the case's tenant, but without the role: the caller says "role not held"
    assert found is not None and found.may_work and not found.may_own(ROLE)


async def test_an_unknown_user_is_none_and_the_rest_of_the_pool_is_not_asked() -> None:
    users = Users({}, missing=True)
    assert await staff_in_pool(users, POOL, USER, ROLE) is None  # type: ignore[arg-type]
    assert users.asked == [CASE_TENANT]
