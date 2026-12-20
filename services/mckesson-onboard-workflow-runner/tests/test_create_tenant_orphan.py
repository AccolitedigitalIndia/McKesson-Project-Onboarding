"""``create_tenant`` after a failed try: the tenant the user-service already made is reused.

The user-service commits a tenant at once, outside the runner's transaction. When a later step of
the event fails the runner rolls back, and the tenant stays behind with no case (an orphan). The
runner marks the tenant as the Salesforce Account's in a transaction of its own that commits at
once, so the same event sent again finds it, not ``tenant_code_taken`` for ever. A tenant without
that marker is reused only when its code is the one made from this opportunity and it has no case
and no contact; a guessed code of a tenant someone else made is refused.
No database: a stand-in user-service that keeps its tenants between tries, and a stand-in for the
rolled-back part (the cases) and for the committed marker.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest

from app.errors import ApiError
from app.identity import TenantInfo
from app.runtime.actions import tenant as tenant_module
from app.runtime.actions.base import Context
from app.runtime.actions.tenant import CreateTenant
from app.tenant_code import looks_derived, tenant_code_for

OPPORTUNITY = "006-orphan-1"
NAME = "Patel Ophthalmology"
SF = "001-orphan-1"


@dataclass
class UserService:
    """What the user-service has committed: it survives a rollback of the runner."""

    tenants: dict[str, tuple[uuid.UUID, str]] = field(default_factory=dict)  # code -> (uid, name)

    async def create_tenant(self, code: str, name: str) -> tuple[uuid.UUID, bool]:
        if code in self.tenants:
            return self.tenants[code][0], False
        uid = uuid.uuid4()
        self.tenants[code] = (uid, name)
        return uid, True

    async def tenants_by_uid(self, uids: Any) -> dict[uuid.UUID, TenantInfo]:
        found = {}
        for code, (uid, name) in self.tenants.items():
            if uid in set(uids):
                found[uid] = TenantInfo(uid, code, name)
        return found


@dataclass
class Runtime:
    """The runner's own transaction: what is in it goes when it is rolled back."""

    cases: dict[uuid.UUID, list[str]] = field(default_factory=dict)  # tenant -> opportunities
    ids: dict[str, uuid.UUID] = field(default_factory=dict)  # salesforce account -> tenant
    tenant_ids: list[tuple[uuid.UUID, str, str]] = field(default_factory=list)
    contacts: set[uuid.UUID] = field(default_factory=set)  # tenants that have an external user
    locked: list[str] = field(default_factory=list)

    def rollback(self) -> None:
        """The marker is in a transaction of its own: it stays. The cases go."""
        self.cases.clear()


class FakeIds:
    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime

    async def tenant_of(self, id_type: str, value: str) -> uuid.UUID | None:
        return self.runtime.ids.get(value)

    async def record(
        self, tenant_uid: uuid.UUID, case: Any, id_type: str, value: str, *a: Any
    ) -> bool:
        self.runtime.ids[value] = tenant_uid
        self.runtime.tenant_ids.append((tenant_uid, id_type, value))
        return True

    async def for_tenant(self, tenant_uid: uuid.UUID) -> list[Any]:
        return [
            SimpleNamespace(id_type=t, id_value=v)
            for (uid, t, v) in self.runtime.tenant_ids
            if uid == tenant_uid
        ]


async def _has_contact(runtime: Runtime, uid: uuid.UUID) -> bool:
    return uid in runtime.contacts


def _ctx(
    users: UserService, runtime: Runtime, opportunity: str = OPPORTUNITY, **tenant: Any
) -> Context:
    class Repo:
        session = object()
        identity = SimpleNamespace(
            tenants=users.tenants_by_uid,
            tenant_has_external_user=lambda uid: _has_contact(runtime, uid),
        )

        async def lock_tenant_code(self, code: str) -> None:
            runtime.locked.append(code)

        async def remember_tenant(self, tenant_uid: uuid.UUID, sf_id: str) -> None:
            await FakeIds(runtime).record(tenant_uid, None, "salesforce_account", sf_id)

        async def create_tenant(self, code: str, name: str) -> tuple[uuid.UUID, bool]:
            return await users.create_tenant(code, name)

        async def case_opportunities(self, tenant_uid: uuid.UUID) -> list[str]:
            return runtime.cases.get(tenant_uid, [])

    event = SimpleNamespace(
        subject=SimpleNamespace(kind="opportunity", ident=opportunity),
        tenant=SimpleNamespace(
            **{"name": NAME, "code": None, "salesforce_account_id": SF, **tenant}
        ),
    )
    return Context(repo=Repo(), event=event, definition=SimpleNamespace())  # type: ignore[arg-type]


@pytest.fixture
def runtime(monkeypatch: pytest.MonkeyPatch) -> Runtime:
    state = Runtime()
    monkeypatch.setattr(tenant_module, "TenantIdRepository", lambda session: FakeIds(state))
    return state


async def test_the_same_event_sent_again_after_a_failed_try_finds_its_own_tenant(
    runtime: Runtime,
) -> None:
    users = UserService()
    first = _ctx(users, runtime)
    await CreateTenant(CreateTenant.params_model()).execute(first)
    assert first.tenant_created is True
    runtime.rollback()  # a later step failed: the runner's transaction is gone, the tenant is not
    assert len(users.tenants) == 1

    again = _ctx(users, runtime)
    await CreateTenant(CreateTenant.params_model()).execute(again)  # no 409
    assert again.tenant_uid == first.tenant_uid
    assert again.tenant_created is False  # this try did not make it
    assert len(users.tenants) == 1  # and no second tenant


async def test_a_tenant_with_another_opportunitys_case_is_still_refused(runtime: Runtime) -> None:
    users = UserService()
    uid, _ = await users.create_tenant(tenant_code_for(OPPORTUNITY), NAME)
    runtime.cases[uid] = ["006-someone-else"]
    with pytest.raises(ApiError) as caught:
        await CreateTenant(CreateTenant.params_model()).execute(_ctx(users, runtime))
    assert caught.value.status_code == 409 and caught.value.code == "tenant_code_taken"


async def test_a_sender_chosen_code_of_a_foreign_empty_tenant_is_refused(runtime: Runtime) -> None:
    users = UserService()
    await users.create_tenant("ACME_ODD_1", "Someone else")  # no case, another name
    with pytest.raises(ApiError) as caught:
        await CreateTenant(CreateTenant.params_model()).execute(
            _ctx(users, runtime, code="ACME_ODD_1")
        )
    assert caught.value.code == "tenant_code_taken"
    assert runtime.ids == {}, "a tenant that is not ours is never marked"


async def test_a_guessed_code_and_name_of_an_invited_customers_tenant_is_refused(
    runtime: Runtime,
) -> None:
    """The invitation-service made this tenant: no case, no marker, same name, a guessable code."""
    users = UserService()
    uid, _ = await users.create_tenant("ACME_INV_1", NAME)
    runtime.contacts.add(uid)
    with pytest.raises(ApiError) as caught:
        await CreateTenant(CreateTenant.params_model()).execute(
            _ctx(users, runtime, code="ACME_INV_1")
        )
    assert caught.value.status_code == 409 and caught.value.code == "tenant_code_taken"
    assert runtime.ids == {}


async def test_the_derived_code_of_a_tenant_that_has_a_contact_is_refused_without_a_marker(
    runtime: Runtime,
) -> None:
    users = UserService()
    uid, _ = await users.create_tenant(tenant_code_for(OPPORTUNITY), NAME)
    runtime.contacts.add(uid)
    with pytest.raises(ApiError) as caught:
        await CreateTenant(CreateTenant.params_model()).execute(_ctx(users, runtime))
    assert caught.value.code == "tenant_code_taken"


async def test_an_orphan_left_before_the_marker_was_written_is_reused_for_the_derived_code(
    runtime: Runtime,
) -> None:
    users = UserService()
    uid, _ = await users.create_tenant(tenant_code_for(OPPORTUNITY), NAME)  # died before marking
    ctx = _ctx(users, runtime)
    await CreateTenant(CreateTenant.params_model()).execute(ctx)
    assert ctx.tenant_uid == uid and runtime.ids[SF] == uid


async def test_a_sender_chosen_code_is_reused_after_a_failed_try_by_its_marker(
    runtime: Runtime,
) -> None:
    users = UserService()
    await CreateTenant(CreateTenant.params_model()).execute(_ctx(users, runtime, code="ACME_ODD_2"))
    runtime.rollback()
    again = _ctx(users, runtime, code="ACME_ODD_2")
    await CreateTenant(CreateTenant.params_model()).execute(again)
    assert again.tenant_uid is not None and len(users.tenants) == 1


async def test_a_tenant_is_marked_in_the_committed_transaction_not_the_events(
    runtime: Runtime,
) -> None:
    users = UserService()
    ctx = _ctx(users, runtime)
    await CreateTenant(CreateTenant.params_model()).execute(ctx)
    runtime.rollback()
    assert runtime.ids[SF] == ctx.tenant_uid
    assert runtime.locked == [tenant_code_for(OPPORTUNITY)], "the code is locked first"


# ------------------------------------------------------- a tenant marked for another account
OTHER_OPPORTUNITY, OTHER_SF = "006-orphan-2", "001-orphan-2"


async def test_a_sender_chosen_code_in_the_shape_of_another_opportunitys_own_is_refused(
    runtime: Runtime,
) -> None:
    """Event A (opportunity 1) names the code that opportunity 2 would make for itself: it could
    pre-empt that tenant, and opportunity 2's event would then take it over."""
    users = UserService()
    with pytest.raises(ApiError) as caught:
        await CreateTenant(CreateTenant.params_model()).execute(
            _ctx(users, runtime, code=tenant_code_for(OTHER_OPPORTUNITY))
        )
    assert caught.value.status_code == 409 and caught.value.code == "tenant_code_reserved"
    assert users.tenants == {} and runtime.ids == {}, "nothing is made, nothing is marked"


async def test_a_returning_customers_second_opportunity_may_carry_the_first_ones_code(
    runtime: Runtime,
) -> None:
    """The customer is found by its Salesforce Account BEFORE the code is judged: a second
    opportunity that echoes the tenant code of the first one gets the same tenant, not a 409."""
    users = UserService()
    first = _ctx(users, runtime)
    await CreateTenant(CreateTenant.params_model()).execute(first)
    runtime.rollback()
    second = _ctx(users, runtime, opportunity=OTHER_OPPORTUNITY, code=tenant_code_for(OPPORTUNITY))
    await CreateTenant(CreateTenant.params_model()).execute(second)
    assert second.tenant_uid == first.tenant_uid and second.tenant_created is False
    assert len(users.tenants) == 1


@pytest.mark.parametrize("code", ["OPP_20260101", "OPP_DEADBEEF"])
async def test_a_custom_code_that_looks_like_a_hash_is_allowed(runtime: Runtime, code: str) -> None:
    users = UserService()
    ctx = _ctx(users, runtime, code=code)
    await CreateTenant(CreateTenant.params_model()).execute(ctx)
    assert ctx.tenant_created is True and code in users.tenants


async def test_an_event_may_name_its_own_derived_code(runtime: Runtime) -> None:
    users = UserService()
    ctx = _ctx(users, runtime, code=tenant_code_for(OPPORTUNITY))
    await CreateTenant(CreateTenant.params_model()).execute(ctx)
    assert ctx.tenant_created is True


async def test_a_tenant_marked_for_another_account_is_never_taken_even_by_its_derived_code(
    runtime: Runtime,
) -> None:
    """Event A's tenant was marked (committed) and A's event rolled back: no case, no contact. The
    event of the opportunity whose own code it is must NOT take it over."""
    users = UserService()
    uid, _ = await users.create_tenant(tenant_code_for(OTHER_OPPORTUNITY), "A's customer")
    await FakeIds(runtime).record(uid, None, "salesforce_account", SF)  # marked for account SF
    with pytest.raises(ApiError) as caught:
        await CreateTenant(CreateTenant.params_model()).execute(
            _ctx(users, runtime, opportunity=OTHER_OPPORTUNITY, salesforce_account_id=OTHER_SF)
        )
    assert caught.value.status_code == 409 and caught.value.code == "tenant_code_taken"
    assert (uid, "salesforce_account", OTHER_SF) not in runtime.tenant_ids, "and not marked too"


async def test_a_sender_chosen_code_of_a_tenant_marked_for_another_account_is_refused(
    runtime: Runtime,
) -> None:
    users = UserService()
    first = _ctx(users, runtime, code="ACME_ODD_9")
    await CreateTenant(CreateTenant.params_model()).execute(first)  # marked for SF
    runtime.rollback()
    with pytest.raises(ApiError) as caught:
        await CreateTenant(CreateTenant.params_model()).execute(
            _ctx(
                users,
                runtime,
                opportunity=OTHER_OPPORTUNITY,
                code="ACME_ODD_9",
                salesforce_account_id=OTHER_SF,
            )
        )
    assert caught.value.code == "tenant_code_taken"
    assert len(users.tenants) == 1


@pytest.mark.parametrize(
    ("code", "derived"),
    [
        (tenant_code_for("006-4411"), True),
        (tenant_code_for("X"), True),
        (tenant_code_for("006 4411 abc"), True),
        (tenant_code_for(""), False),  # digest only: made only from an id with no letter or digit
        ("OPP_20260101", False),  # a code a sender may choose
        ("OPP_DEADBEEF", False),
        ("OPP_PATEL", False),
        ("ACME_ODD_1", False),
        ("OPP_ZZZZZZZZ", False),  # not hex
        ("OPP__ABCD1234", False),  # an empty readable part is not what tenant_code_for makes
        ("OPP_A__B_ABCD1234", False),  # nor a doubled underscore
        ("OPP_ABCDEFGHIJKLM_ABCD1234", False),  # nor a readable part longer than 12
    ],
)
def test_the_shape_of_a_derived_code(code: str, derived: bool) -> None:
    assert looks_derived(code) is derived
