"""Two callers at once: each change is applied, and reported, exactly once.

Both callers run on separate database sessions, so they really race.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID
from mckesson_db.constants import UserStatus
from mckesson_db.models import AuthGroup, AuthGroupPermission
from sqlalchemy import update

from app.access_repository import AccessRepository
from app.db import build_engine, build_session_factory
from app.errors import RoleHasNoPermissionsError
from app.repository import UserRepository
from itests.test_roles_and_permissions import (
    WHY,
    new_group,
    new_permission,
    new_staff,
    new_usable_group,
)
from testing.helpers import events, make_settings


async def test_two_simultaneous_status_changes_are_reported_once(
    client: httpx.AsyncClient, database_url: str
) -> None:
    """The first writer is held open after it read the user; the second starts meanwhile.

    Without a row lock the second would read "active" too, and both would report a change. With
    it the second waits for the first to commit, then finds the user already disabled.
    """
    uid = uuid.UUID(await new_staff(client))
    engine = build_engine(make_settings(database_url))
    factory = build_session_factory(engine)
    first_has_read = asyncio.Event()

    async def first() -> bool:
        async with factory() as session:
            repo = UserRepository(session)
            original = repo._apply

            async def held_open(*args: Any, **kwargs: Any) -> Any:
                first_has_read.set()
                await asyncio.sleep(0.5)  # the second caller issues its read in this window
                return await original(*args, **kwargs)

            repo._apply = held_open  # type: ignore[method-assign]
            return (await repo.set_status(uid, UserStatus.DISABLED, None)).changed

    async def second() -> bool:
        await first_has_read.wait()
        async with factory() as session:
            return (
                await UserRepository(session).set_status(uid, UserStatus.DISABLED, None)
            ).changed

    try:
        results = await asyncio.gather(first(), second())
    finally:
        await engine.dispose()

    assert sorted(results) == [False, True], results  # one change, reported once


async def test_two_simultaneous_revokes_are_one_204_one_404_and_one_log_line(
    client: httpx.AsyncClient, logs: list[dict[str, Any]]
) -> None:
    user, group = await new_staff(client), await new_usable_group(client)
    assignment = (
        await client.post("/user-groups", json={"user_uid": user, "group_uid": group["uid"]})
    ).json()["uid"]
    logs.clear()

    results = await asyncio.gather(
        client.delete(f"/user-groups/{assignment}"), client.delete(f"/user-groups/{assignment}")
    )

    assert sorted(r.status_code for r in results) == [204, 404]  # never a 500
    revoked = [e for e in events(logs, timed=False) if e["event"] == "role_assignment_deactivated"]
    assert len(revoked) == 1
    assert str(revoked[0]["user_uid"]) == user


async def test_an_assignment_waits_for_a_removal_of_the_roles_last_permission(
    client: httpx.AsyncClient, database_url: str
) -> None:
    """A role must carry an active permission when it is assigned, even against a concurrent edit.

    The remover deactivates the role's only mapping and holds its transaction open. The assignment
    checks "does the role still carry a permission?" meanwhile. A plain read would see the old,
    committed mapping and save a role that grants nothing; with the shared row lock the check waits
    for the remover to commit, then sees the mapping gone and refuses.
    """
    staff = uuid.UUID(await new_staff(client))
    group, permission = await new_group(client), await new_permission(client)
    mapped = await client.post(
        f"/auth-groups/{group['uid']}/permissions",
        json={**WHY, "permission_uid": permission["uid"]},
    )
    assert mapped.status_code == 201, mapped.text
    group_uid, permission_uid = uuid.UUID(str(group["uid"])), uuid.UUID(str(permission["uid"]))
    engine = build_engine(make_settings(database_url))
    factory = build_session_factory(engine)

    async def assign() -> None:
        async with factory() as session:
            await AccessRepository(session).assign(
                staff, group_uid, PROVIDER_SOLUTIONS_TENANT_UID, None
            )

    try:
        async with factory() as remover:
            await remover.execute(
                update(AuthGroupPermission)
                .where(
                    AuthGroupPermission.group_uid == group_uid,
                    AuthGroupPermission.permission_uid == permission_uid,
                )
                .values(is_active=False)
            )  # not committed yet
            assigning = asyncio.create_task(assign())
            await asyncio.sleep(0.5)  # the assignment reaches its check in this window
            assert not assigning.done(), "the check did not wait for the uncommitted removal"
            await remover.commit()
            with pytest.raises(RoleHasNoPermissionsError):
                await asyncio.wait_for(assigning, timeout=5)
    finally:
        await engine.dispose()

    assert (await client.get("/user-groups", params={"user_uid": str(staff)})).json()["total"] == 0


_EDITORS = {
    "deactivate_role": lambda repo, group, permission: repo.deactivate_group(group),
    "remove_mapping": lambda repo, group, permission: repo.remove_group_permission(
        group, permission
    ),
    "replace_mappings": lambda repo, group, permission: repo.set_group_permissions(group, [], None),
    "deactivate_permission": lambda repo, group, permission: repo.deactivate_permission(permission),
}


@pytest.mark.parametrize("editor", sorted(_EDITORS))
async def test_an_assignment_and_an_edit_of_the_role_never_deadlock(
    client: httpx.AsyncClient, database_url: str, editor: str
) -> None:
    """Assigning a role while someone edits it ends one way or the other, never as a deadlock.

    The assignment takes locks on the role, its mappings and their permissions; each editor takes
    some of the same rows. Postgres aborts one side with 40P01 if two transactions wait on each
    other, and nothing in the service would turn that into an answer. Each round is a fresh role
    and person, started together on separate sessions, and the only accepted outcomes are "assigned"
    and "refused: the role grants nothing".
    """
    engine = build_engine(make_settings(database_url))
    factory = build_session_factory(engine)
    problems: list[BaseException] = []

    async def run_assign(staff: uuid.UUID, group: uuid.UUID) -> None:
        async with factory() as session:
            await AccessRepository(session).assign(
                staff, group, PROVIDER_SOLUTIONS_TENANT_UID, None
            )

    async def run_edit(group: uuid.UUID, permission: uuid.UUID) -> None:
        async with factory() as session:
            await _EDITORS[editor](AccessRepository(session), group, permission)

    try:
        for round_number in range(20):
            staff = uuid.UUID(await new_staff(client, f"deadlock{round_number}@mckesson.com"))
            group, permission = await new_group(client), await new_permission(client)
            mapped = await client.post(
                f"/auth-groups/{group['uid']}/permissions",
                json={**WHY, "permission_uid": permission["uid"]},
            )
            assert mapped.status_code == 201, mapped.text
            group_uid = uuid.UUID(str(group["uid"]))
            permission_uid = uuid.UUID(str(permission["uid"]))
            results = await asyncio.wait_for(
                asyncio.gather(
                    run_assign(staff, group_uid),
                    run_edit(group_uid, permission_uid),
                    return_exceptions=True,
                ),
                timeout=20,
            )
            problems += [
                r
                for r in results
                if isinstance(r, BaseException) and not isinstance(r, RoleHasNoPermissionsError)
            ]
    finally:
        await engine.dispose()

    assert not problems, [repr(p) for p in problems]


async def test_an_edit_that_changes_the_role_then_its_mapping_does_not_deadlock_an_assignment(
    client: httpx.AsyncClient, database_url: str
) -> None:
    """The order the reviewer described: one transaction updates the role, then its mapping.

    The assignment must take the role's lock before the mapping's. If it took the mapping first it
    would hold it while waiting for the role, and the editor would hold the role while waiting for
    the mapping: Postgres aborts one of them with 40P01. With the role first, the assignment waits
    for the editor to finish and then sees what it left (here: nothing granted, so it refuses).
    """
    staff = uuid.UUID(await new_staff(client))
    group, permission = await new_group(client), await new_permission(client)
    mapped = await client.post(
        f"/auth-groups/{group['uid']}/permissions",
        json={**WHY, "permission_uid": permission["uid"]},
    )
    assert mapped.status_code == 201, mapped.text
    group_uid = uuid.UUID(str(group["uid"]))
    engine = build_engine(make_settings(database_url))
    factory = build_session_factory(engine)

    async def assign() -> None:
        async with factory() as session:
            await AccessRepository(session).assign(
                staff, group_uid, PROVIDER_SOLUTIONS_TENANT_UID, None
            )

    try:
        async with factory() as editor:
            await editor.execute(
                update(AuthGroup).where(AuthGroup.uid == group_uid).values(is_active=False)
            )  # the role first, not committed
            assigning = asyncio.create_task(assign())
            await asyncio.sleep(1.0)  # the assignment reaches its locks in this window
            await editor.execute(
                update(AuthGroupPermission)
                .where(AuthGroupPermission.group_uid == group_uid)
                .values(is_active=False)
            )  # then its mapping
            await editor.commit()
            with pytest.raises(RoleHasNoPermissionsError):
                await asyncio.wait_for(assigning, timeout=10)
    finally:
        await engine.dispose()
