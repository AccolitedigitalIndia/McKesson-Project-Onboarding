"""``StaffRepository.holds`` does not download the list of a role's members on every call."""

from __future__ import annotations

import uuid
from collections.abc import Iterable

import pytest
from mckesson_db.access import TenantScope

from app.identity import RoleMember
from app.repository import staff
from app.repository.staff import StaffRepository

PERSON, OTHER = uuid.uuid4(), uuid.uuid4()
TENANT = uuid.uuid4()


class Directory:
    def __init__(self) -> None:
        self.asked: list[tuple[str, tuple[uuid.UUID, ...] | None]] = []
        self.members = [RoleMember(PERSON, "Ann")]

    async def role_members(
        self, role: str, tenant_uids: Iterable[uuid.UUID] | None
    ) -> list[RoleMember]:
        self.asked.append((role, None if tenant_uids is None else tuple(sorted(tenant_uids))))
        return list(self.members)


def scope(*tenants: uuid.UUID) -> TenantScope:
    return TenantScope(everything=False, tenant_uids=frozenset(tenants))


class Clock:
    now = 1000.0


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(staff.time, "monotonic", lambda: fake.now)
    return fake


async def test_a_second_question_inside_the_window_is_answered_from_the_kept_list(
    clock: Clock,
) -> None:
    directory = Directory()
    repo = StaffRepository(directory)  # type: ignore[arg-type]
    assert await repo.holds(PERSON, "mdm.specialist", scope(TENANT)) is True
    assert await repo.holds(OTHER, "mdm.specialist", scope(TENANT)) is False
    assert len(directory.asked) == 1


async def test_the_list_is_asked_again_after_the_window_so_a_removed_role_stops_counting(
    clock: Clock,
) -> None:
    directory = Directory()
    repo = StaffRepository(directory)  # type: ignore[arg-type]
    assert await repo.holds(PERSON, "mdm.specialist", scope(TENANT)) is True
    directory.members = []  # an administrator removed the role
    clock.now += staff.HOLDS_SECONDS + 1
    assert await repo.holds(PERSON, "mdm.specialist", scope(TENANT)) is False
    assert len(directory.asked) == 2


async def test_each_role_and_tenant_set_has_its_own_entry_and_the_total_is_bounded(
    clock: Clock,
) -> None:
    directory = Directory()
    repo = StaffRepository(directory)  # type: ignore[arg-type]
    for i in range(staff.MAX_KEPT + 20):
        await repo.holds(PERSON, f"role.{i}", scope(TENANT))
    assert len(staff._kept[directory]) <= staff.MAX_KEPT
    await repo.holds(PERSON, "role.1", scope(uuid.uuid4()))  # another tenant: another entry
    assert directory.asked[-1][0] == "role.1"


async def test_an_empty_scope_holds_nothing_and_asks_nothing(clock: Clock) -> None:
    directory = Directory()
    repo = StaffRepository(directory)  # type: ignore[arg-type]
    assert await repo.holds(PERSON, "mdm.specialist", scope()) is False
    assert await repo.holds(None, "mdm.specialist", scope(TENANT)) is False
    assert directory.asked == []


async def test_the_kept_lists_belong_to_one_directory(clock: Clock) -> None:
    one, two = Directory(), Directory()
    two.members = []
    assert await StaffRepository(one).holds(PERSON, "r", scope(TENANT)) is True  # type: ignore[arg-type]
    assert await StaffRepository(two).holds(PERSON, "r", scope(TENANT)) is False  # type: ignore[arg-type]


async def test_a_fresh_question_skips_the_kept_list_so_a_removed_role_stops_counting_at_once(
    clock: Clock,
) -> None:
    directory = Directory()
    repo = StaffRepository(directory)  # type: ignore[arg-type]
    assert await repo.holds(PERSON, "mdm.specialist", scope(TENANT)) is True  # kept
    directory.members = []  # an administrator removed the role, inside the window
    assert await repo.holds(PERSON, "mdm.specialist", scope(TENANT)) is True  # the kept list
    assert await repo.holds(PERSON, "mdm.specialist", scope(TENANT), fresh=True) is False
    assert len(directory.asked) == 2


async def test_a_burst_on_a_cold_key_makes_one_call(clock: Clock) -> None:
    import asyncio

    directory = Directory()
    gate = asyncio.Event()
    original = directory.role_members
    started = asyncio.Event()  # the first call is in flight

    async def slow(role: str, tenants: Iterable[uuid.UUID] | None) -> list[RoleMember]:
        started.set()
        await gate.wait()
        return await original(role, tenants)

    directory.role_members = slow  # type: ignore[method-assign]
    repo = StaffRepository(directory)  # type: ignore[arg-type]
    asking = [
        asyncio.create_task(repo.holds(PERSON, "mdm.specialist", scope(TENANT))) for _ in range(8)
    ]
    await started.wait()  # no clock: the call is waiting on the gate
    for _ in range(3):  # zero-length yields (no time): the other callers reach the shared call
        await asyncio.sleep(0)
    gate.set()
    assert await asyncio.gather(*asking) == [True] * 8
    assert len(directory.asked) == 1


async def test_a_failed_call_is_shared_by_the_burst_and_is_not_kept(clock: Clock) -> None:
    import asyncio

    directory = Directory()
    gate = asyncio.Event()
    calls = 0
    started = asyncio.Event()

    async def failing(role: str, tenants: Iterable[uuid.UUID] | None) -> list[RoleMember]:
        nonlocal calls
        calls += 1
        started.set()
        await gate.wait()
        raise RuntimeError("down")

    directory.role_members = failing  # type: ignore[method-assign]
    repo = StaffRepository(directory)  # type: ignore[arg-type]
    asking = [
        asyncio.create_task(repo.holds(PERSON, "mdm.specialist", scope(TENANT))) for _ in range(3)
    ]
    await started.wait()
    for _ in range(3):  # zero-length yields (no time): the other callers reach the shared call
        await asyncio.sleep(0)
    gate.set()
    results = await asyncio.gather(*asking, return_exceptions=True)
    assert all(isinstance(r, RuntimeError) for r in results) and calls == 1
    assert staff._kept.get(directory, {}) == {}
