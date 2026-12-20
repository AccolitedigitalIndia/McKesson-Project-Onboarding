"""The users who hold a role (internal or external, by the role's type): whom a person may pick for
a task (the owner of a case), and who may do a team's work.

The user-service owns users, roles and memberships (ADR-0008): this asks it (``GET /role-members``),
the runner reads no ``onboard.*`` table.
"""

from __future__ import annotations

import asyncio
import time
import uuid
import weakref
from dataclasses import dataclass

from mckesson_db.access import TenantScope
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.identity import UserDirectory
from app.identity import current as current_identity

# ``holds`` asks who holds a role in a tenant set and looks the person up in the list. The list is
# kept for a few seconds for each (role, tenants), at most ``MAX_KEPT`` lists for each directory, so
# a burst of task completions does not download it each time; a role an administrator removes
# stops counting after at most ``HOLDS_SECONDS`` (``holds(..., fresh=True)`` skips the lists: the
# approval of a task uses it). Held weakly by directory, so a test's own stand-in never sees
# another's lists. One question at a time for each key: a burst on a cold key shares one call.
HOLDS_SECONDS = 15.0
MAX_KEPT = 128
_Key = tuple[str, tuple[uuid.UUID, ...] | None]
_kept: weakref.WeakKeyDictionary[object, dict[_Key, tuple[float, list[Staff]]]] = (
    weakref.WeakKeyDictionary()
)
_asking: weakref.WeakKeyDictionary[object, dict[_Key, asyncio.Future[list[Staff]]]] = (
    weakref.WeakKeyDictionary()
)


@dataclass(frozen=True)
class Staff:
    user_uid: uuid.UUID
    display_name: str
    role: str


class StaffRepository:
    def __init__(self, directory: UserDirectory | None = None) -> None:
        self._directory = directory

    @property
    def directory(self) -> UserDirectory:
        return self._directory if self._directory is not None else current_identity()

    async def with_role(self, role: str, scope: TenantScope) -> list[Staff]:
        """The active users of the role's own type (an internal role: staff; an external role: a
        customer contact) who hold the role in at least one tenant, by name. With a
        ``scope`` only those who belong to a tenant it allows (no tenants: nobody)."""
        if not scope.everything and not scope.tenant_uids:
            return []
        tenants = None if scope.everything else sorted(scope.tenant_uids)
        members = await self.directory.role_members(role, tenants)
        return [Staff(m.user_uid, m.display_name, role) for m in members]

    async def next_round_robin(
        self, session: AsyncSession, role: str, case_uid: uuid.UUID
    ) -> Staff | None:
        """The person of ``role`` who is next in turn for a task of this onboarding, or None when
        nobody holds the role.

        They are active internal users who hold the role and belong to the internal tenant that
        works the case. The one given a task least recently goes first (someone never given one,
        before anyone else); ties go to who holds fewer tasks, then by name. The turn is read under
        a lock held until the transaction ends, so two tasks made at once go to two people.
        """
        # TODO: round robin is a first rule and may be replaced later (people who are away, open
        # work, the case owner). Keep the choice in this one method; callers only ask who is next.
        # Returning None is part of the contract: the task then goes to its fallback role.
        return await self._pick(
            session,
            role,
            case_uid,
            lock=f"task_round_robin:{role}",
            order=(
                "(SELECT max(t.created_at) FROM runtime.task t "
                "WHERE t.for_user_uid = u.uid) ASC NULLS FIRST, "
                "(SELECT count(*) FROM runtime.task t WHERE t.for_user_uid = u.uid)"
            ),
        )

    async def next_owner(
        self, session: AsyncSession, role: str, case_uid: uuid.UUID
    ) -> Staff | None:
        """The person of ``role`` who should own this onboarding, or None when nobody holds the
        role (then a person has to pick the owner).

        The same people as ``next_round_robin``. The one who owns the fewest open cases goes first
        (a case is open while it is active, on hold or postponed); ties go to who was given a case
        longest ago, then by name. Each case given to someone counts at once, so the next case goes
        to the next person: a round robin that stays fair as cases close. Read under a lock.
        """
        # TODO: the same note as ``next_round_robin``: this is the first rule for who owns a case
        # and it may change (people who are away, weights, the customer's region). Keep it here.
        owned = "FROM runtime.onboarding_case oc WHERE oc.owner_user_uid = u.uid"
        return await self._pick(
            session,
            role,
            case_uid,
            lock=f"case_owner_round_robin:{role}",
            order=(
                f"(SELECT count(*) {owned} AND oc.status IN ('active', 'on_hold', 'postponed')), "
                f"(SELECT max(oc.created_at) {owned}) ASC NULLS FIRST"
            ),
        )

    async def _pick(
        self, session: AsyncSession, role: str, case_uid: uuid.UUID, *, lock: str, order: str
    ) -> Staff | None:
        """The first person of ``role`` for the order given, under a lock held to the end of the
        transaction. The people: active internal users who hold the role and belong to the internal
        tenant that works the case; the user-service says who they are (``role_members``), the
        order is read from the runner's own tables. The lock is taken before that call, so two
        tasks made at once go to two people."""
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": lock}
        )
        tenant = (
            await session.execute(
                text("SELECT owning_tenant_uid FROM runtime.onboarding_case WHERE uid = :c"),
                {"c": case_uid},
            )
        ).scalar_one_or_none()
        if tenant is None:
            return None
        members = await self.directory.role_members(role, [tenant])
        if not members:
            return None
        row = (
            await session.execute(
                text(
                    "SELECT u.uid FROM unnest(CAST(:uids AS uuid[]), CAST(:names AS text[])) "
                    f"AS u(uid, display_name) ORDER BY {order}, u.display_name, u.uid LIMIT 1"
                ),
                {"uids": [m.user_uid for m in members], "names": [m.display_name for m in members]},
            )
        ).first()
        if row is None:
            return None
        chosen = next(m for m in members if m.user_uid == row[0])
        return Staff(chosen.user_uid, chosen.display_name, role)

    async def holds(
        self,
        user_uid: uuid.UUID | None,
        role: str,
        scope: TenantScope,
        *,
        fresh: bool = False,
    ) -> bool:
        """Whether the user holds the role (in a tenant ``scope`` allows, when one is given).

        The list of members is kept for ``HOLDS_SECONDS``; ``fresh=True`` reads it again (use it
        where a person's right to act is decided, so a removed role stops counting at once)."""
        if user_uid is None:
            return False
        directory = self.directory
        if not scope.everything and not scope.tenant_uids:
            return False
        if fresh:
            found = await self.with_role(role, scope)
            return any(s.user_uid == user_uid for s in found)
        key = (
            role,
            None if scope.everything else tuple(sorted(scope.tenant_uids)),
        )
        now = time.monotonic()
        kept = _kept.setdefault(directory, {})
        hit = kept.get(key)
        if hit is not None and hit[0] > now:
            return any(s.user_uid == user_uid for s in hit[1])
        for stale in [k for k, (until, _) in kept.items() if until <= now]:
            del kept[stale]
        members = await self._ask_once(directory, key, role, scope, kept)
        return any(s.user_uid == user_uid for s in members)

    async def _ask_once(
        self,
        directory: object,
        key: _Key,
        role: str,
        scope: TenantScope,
        kept: dict[_Key, tuple[float, list[Staff]]],
    ) -> list[Staff]:
        """One call to the user-service for a key, however many callers wait on it."""
        asking = _asking.setdefault(directory, {})
        pending = asking.get(key)
        if pending is not None:
            return await asyncio.shield(pending)
        future: asyncio.Future[list[Staff]] = asyncio.get_running_loop().create_future()
        asking[key] = future
        try:
            found = await self.with_role(role, scope)
        except asyncio.CancelledError:
            future.cancel()
            raise
        except Exception as exc:
            future.set_exception(exc)
            future.exception()  # read, so nobody's silence is reported as "never retrieved"
            raise
        finally:
            del asking[key]
        future.set_result(found)
        if len(kept) >= MAX_KEPT:
            kept.pop(next(iter(kept)))  # the oldest
        kept[key] = (time.monotonic() + HOLDS_SECONDS, found)
        return found

    async def roles_of(self, user_uid: uuid.UUID) -> frozenset[str]:
        """The active roles the user holds (a staff member's roles add together over every
        internal tenant they belong to). Inactive roles count for nothing."""
        return await self.directory.roles(user_uid)
