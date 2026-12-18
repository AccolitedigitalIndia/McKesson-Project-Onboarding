"""The internal users who hold a role: whom a person may pick for a task (the owner of a case)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from mckesson_db.access import TenantScope
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Staff:
    user_uid: uuid.UUID
    display_name: str
    role: str


class StaffRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def with_role(self, role: str, scope: TenantScope | None = None) -> list[Staff]:
        """The active internal users who hold the role in at least one tenant, by name. With a
        ``scope`` only those who belong to a tenant it allows (no tenants: nobody)."""
        if scope is not None and not scope.everything and not scope.tenant_uids:
            return []
        limit = scope is not None and not scope.everything
        rows = await self.session.execute(
            text(
                'SELECT DISTINCT u.uid, u.display_name FROM onboard."user" u '
                "JOIN onboard.user_group ug ON ug.user_uid = u.uid "
                "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
                "WHERE g.group_name = :r AND g.is_active AND u.user_type = 'internal' "
                "AND u.status = 'active' "
                + (
                    "AND EXISTS (SELECT 1 FROM onboard.user_tenant ut "
                    "WHERE ut.user_uid = u.uid AND ut.tenant_uid = ANY(:t)) "
                    if limit
                    else ""
                )
                + "ORDER BY u.display_name, u.uid"
            ),
            {"r": role, **({"t": sorted(scope.tenant_uids)} if limit and scope else {})},
        )
        return [Staff(r[0], str(r[1]), role) for r in rows]

    async def next_round_robin(self, role: str, case_uid: uuid.UUID) -> Staff | None:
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
            role,
            case_uid,
            lock=f"task_round_robin:{role}",
            order=(
                "(SELECT max(t.created_at) FROM runtime.task t "
                "WHERE t.for_user_uid = u.uid) ASC NULLS FIRST, "
                "(SELECT count(*) FROM runtime.task t WHERE t.for_user_uid = u.uid)"
            ),
        )

    async def next_owner(self, role: str, case_uid: uuid.UUID) -> Staff | None:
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
            role,
            case_uid,
            lock=f"case_owner_round_robin:{role}",
            order=(
                f"(SELECT count(*) {owned} AND oc.status IN ('active', 'on_hold', 'postponed')), "
                f"(SELECT max(oc.created_at) {owned}) ASC NULLS FIRST"
            ),
        )

    async def _pick(self, role: str, case_uid: uuid.UUID, *, lock: str, order: str) -> Staff | None:
        """The first person of ``role`` for the order given, under a lock held to the end of the
        transaction. The people: active internal users who hold the role and belong to the internal
        tenant that works the case."""
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": lock}
        )
        row = (
            await self.session.execute(
                text(
                    'SELECT u.uid, u.display_name FROM onboard."user" u '
                    "WHERE u.user_type = 'internal' AND u.status = 'active' "
                    "AND EXISTS (SELECT 1 FROM onboard.user_group ug "
                    "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
                    "WHERE ug.user_uid = u.uid AND g.group_name = :r AND g.is_active) "
                    "AND EXISTS (SELECT 1 FROM onboard.user_tenant ut "
                    "JOIN runtime.onboarding_case c ON c.owning_tenant_uid = ut.tenant_uid "
                    "WHERE ut.user_uid = u.uid AND c.uid = :c) "
                    f"ORDER BY {order}, u.display_name, u.uid LIMIT 1"
                ),
                {"r": role, "c": case_uid},
            )
        ).first()
        return Staff(row[0], str(row[1]), role) if row else None

    async def holds(
        self, user_uid: uuid.UUID | None, role: str, scope: TenantScope | None = None
    ) -> bool:
        """Whether the user holds the role (in a tenant ``scope`` allows, when one is given)."""
        if user_uid is None:
            return False
        return any(s.user_uid == user_uid for s in await self.with_role(role, scope))

    async def roles_of(self, user_uid: uuid.UUID) -> frozenset[str]:
        """The active roles the user holds in any tenant (a staff member's roles add together over
        every internal tenant they belong to). Inactive roles count for nothing."""
        rows = await self.session.execute(
            text(
                "SELECT DISTINCT g.group_name FROM onboard.user_group ug "
                "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
                "WHERE ug.user_uid = :u AND g.is_active"
            ),
            {"u": user_uid},
        )
        return frozenset(str(r[0]) for r in rows)
