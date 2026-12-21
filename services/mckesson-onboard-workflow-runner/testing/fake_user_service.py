"""A stand-in for the user-service in the integration tests.

The runner makes the customer tenant and its contact, and asks everything else it knows of people
and tenants (names, who holds a role, who is staff of a tenant, a person's permissions), through the
user-service's API (``app.identity``). The integration tests have a database and no user-service,
so this class does what the user-service does to the same tables, on the connection the test uses
(so a test sees the rows and rolls them back with everything else). It follows the
user-service's rules: a customer
tenant is external, a code that is an internal tenant's is refused, there is one external user per
email, and a user is added to a tenant once. The real service's own behaviour is tested in its own
project.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.errors import ApiError
from app.identity import (
    BouncedContact,
    Contact,
    Membership,
    PrimaryContact,
    RoleMember,
    TenantInfo,
    UserExists,
)

SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"


class FakeUserService:
    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn
        self.calls: list[str] = []  # the operations asked, in order

    async def create_tenant(self, code: str, name: str) -> tuple[uuid.UUID, bool]:
        self.calls.append("create_tenant")
        try:
            async with self._conn.begin_nested():
                created = (
                    await self._conn.execute(
                        text(
                            "INSERT INTO onboard.tenant (tenant_code, tenant_type, name, "
                            "created_by, updated_by) VALUES (:code, 'external', :name, :sys, :sys) "
                            "ON CONFLICT (tenant_code) DO NOTHING RETURNING uid"
                        ),
                        {"code": code, "name": name, "sys": SYSTEM},
                    )
                ).scalar_one_or_none()
        except DBAPIError as exc:
            # the user-service checks the code the way the table does (422)
            if "tenant_code_format_ck" in str(exc.orig) or "value too long" in str(exc.orig):
                raise ApiError(
                    422,
                    "tenant_code_rejected",
                    "The user service does not accept this tenant: the code takes capital "
                    "letters, digits and _, starting with a letter, up to 25 characters",
                ) from None
            raise
        if created is not None:
            return created, True
        existing = (
            await self._conn.execute(
                text(
                    "SELECT uid FROM onboard.tenant "
                    "WHERE tenant_code = :code AND tenant_type = 'external'"
                ),
                {"code": code},
            )
        ).scalar_one_or_none()
        if existing is None:
            raise ApiError(
                409, "tenant_code_taken", "This tenant code already belongs to another tenant"
            )
        return existing, False

    async def find_external_user(self, email: str) -> Contact | None:
        self.calls.append("find_external_user")
        row = (
            await self._conn.execute(
                text(
                    'SELECT uid, status FROM onboard."user" '
                    "WHERE user_type = 'external' AND lower(email) = lower(:e)"
                ),
                {"e": email},
            )
        ).first()
        if row is None:
            return None
        tenants = await self._conn.execute(
            text("SELECT tenant_uid FROM onboard.user_tenant WHERE user_uid = :u"), {"u": row[0]}
        )
        return Contact(row[0], tuple(r[0] for r in tenants), str(row[1]))

    async def create_external_user(
        self,
        tenant_uid: uuid.UUID,
        email: str,
        display_name: str,
        is_primary: bool,
        status: str,
    ) -> uuid.UUID:
        self.calls.append("create_external_user")
        if await self.find_external_user(email) is not None:
            raise UserExists
        self.calls.pop()  # the look above is not a call the runner made
        user_uid: uuid.UUID = (
            await self._conn.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name, status, '
                    "created_by, updated_by) VALUES ('external', :e, :n, :s, :sys, :sys) "
                    "RETURNING uid"
                ),
                {"e": email, "n": display_name, "s": status, "sys": SYSTEM},
            )
        ).scalar_one()
        await self._conn.execute(
            text(
                "INSERT INTO onboard.user_addon_info (user_uid, user_type, okta_login, "
                "is_primary, created_by, updated_by) "
                "VALUES (:u, 'external', :e, :p, :sys, :sys)"
            ),
            {"u": user_uid, "e": email, "p": is_primary, "sys": SYSTEM},
        )
        await self.add_user_to_tenant(user_uid, tenant_uid)
        self.calls.pop()
        return user_uid

    async def add_user_to_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> None:
        self.calls.append("add_user_to_tenant")
        await self._conn.execute(
            text(
                "INSERT INTO onboard.user_tenant (user_uid, tenant_uid, created_by, updated_by) "
                "VALUES (:u, :t, :sys, :sys) ON CONFLICT (user_uid, tenant_uid) DO NOTHING"
            ),
            {"u": user_uid, "t": tenant_uid, "sys": SYSTEM},
        )

    async def tenant_has_external_user(self, tenant_uid: uuid.UUID) -> bool:
        self.calls.append("tenant_has_external_user")
        count = (
            await self._conn.execute(
                text(
                    'SELECT count(*) FROM onboard.user_tenant ut JOIN onboard."user" u '
                    "ON u.uid = ut.user_uid WHERE ut.tenant_uid = :t AND u.user_type = 'external'"
                ),
                {"t": tenant_uid},
            )
        ).scalar_one()
        return bool(count)

    async def display_names(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
        self.calls.append("display_names")
        wanted = list(dict.fromkeys(uids))
        if not wanted:
            return {}
        rows = await self._conn.execute(
            text('SELECT uid, display_name FROM onboard."user" WHERE uid = ANY(:u)'),
            {"u": wanted},
        )
        return {r[0]: str(r[1]) for r in rows}

    async def membership(self, user_uid: uuid.UUID) -> Membership | None:
        self.calls.append("membership")
        row = (
            await self._conn.execute(
                text(
                    'SELECT u.status, coalesce(a.is_primary, false) FROM onboard."user" u '
                    "LEFT JOIN onboard.user_addon_info a ON a.user_uid = u.uid "
                    "WHERE u.uid = :u AND u.user_type = 'external'"
                ),
                {"u": user_uid},
            )
        ).first()
        if row is None:
            return None
        tenants = await self._conn.execute(
            text(
                "SELECT tenant_uid FROM onboard.user_tenant WHERE user_uid = :u "
                "ORDER BY created_at, tenant_uid"
            ),
            {"u": user_uid},
        )
        return Membership(user_uid, str(row[0]), bool(row[1]), tuple(t[0] for t in tenants))

    async def bounced_contacts(
        self, limit: int, after: tuple[datetime, uuid.UUID] | None = None
    ) -> list[BouncedContact]:
        self.calls.append("bounced_contacts")
        keyset = "AND (a.invitation_bounced_at, a.user_uid) > (:at, :uid) " if after else ""
        params: dict[str, object] = {"n": limit}
        if after:
            params.update(at=after[0], uid=after[1])
        found = await self._conn.execute(
            text(
                "SELECT a.user_uid, a.invitation_bounce_event_id, a.invitation_bounced_at, "
                "a.is_primary FROM onboard.user_addon_info a "
                "JOIN onboard.\"user\" u ON u.uid = a.user_uid AND u.user_type = 'external' "
                "WHERE a.invitation_bounced_at IS NOT NULL "
                "AND a.invitation_bounce_event_id IS NOT NULL "
                "AND (a.invitation_bounce_cleared_at IS NULL "
                "OR a.invitation_bounce_cleared_at < a.invitation_bounced_at) "
                f"{keyset}"
                "ORDER BY a.invitation_bounced_at, a.user_uid LIMIT :n"
            ),
            params,
        )
        rows = found.all()
        result = []
        for r in rows:
            tenants = await self._conn.execute(
                text(
                    "SELECT tenant_uid FROM onboard.user_tenant WHERE user_uid = :u "
                    "ORDER BY created_at, tenant_uid"
                ),
                {"u": r[0]},
            )
            result.append(
                BouncedContact(r[0], str(r[1]), r[2], bool(r[3]), tuple(t[0] for t in tenants))
            )
        return result

    async def primary_contact(self, tenant_uid: uuid.UUID) -> PrimaryContact | None:
        self.calls.append("primary_contact")
        row = (
            await self._conn.execute(
                text(
                    'SELECT u.email, u.status, u.display_name FROM onboard."user" u '
                    "JOIN onboard.user_tenant ut ON ut.user_uid = u.uid AND ut.tenant_uid = :t "
                    "JOIN onboard.user_addon_info a ON a.user_uid = u.uid "
                    "WHERE u.user_type = 'external' AND a.is_primary "
                    "ORDER BY u.created_at, u.uid LIMIT 1"
                ),
                {"t": tenant_uid},
            )
        ).first()
        if row is None:
            return None
        return PrimaryContact(str(row[0]), str(row[1]), str(row[2] or ""))

    async def tenants(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, TenantInfo]:
        self.calls.append("tenants")
        wanted = list(dict.fromkeys(uids))
        if not wanted:
            return {}
        rows = await self._conn.execute(
            text("SELECT uid, tenant_code, name FROM onboard.tenant WHERE uid = ANY(:u)"),
            {"u": wanted},
        )
        return {r[0]: TenantInfo(r[0], str(r[1]), str(r[2])) for r in rows}

    async def tenants_named(self, name: str) -> list[TenantInfo]:
        self.calls.append("tenants_named")
        rows = await self._conn.execute(
            text(
                "SELECT uid, tenant_code, name FROM onboard.tenant "
                "WHERE tenant_type = 'external' AND lower(btrim(name)) = :n ORDER BY tenant_code"
            ),
            {"n": name.strip().lower()},
        )
        return [TenantInfo(r[0], str(r[1]), str(r[2])) for r in rows]

    async def role_members(
        self, role: str, tenant_uids: Iterable[uuid.UUID] | None
    ) -> list[RoleMember]:
        self.calls.append("role_members")
        wanted = None if tenant_uids is None else sorted(set(tenant_uids))
        if wanted is not None and not wanted:
            return []
        if wanted is None:
            # the real user-service's rule: a role of customer contacts is listed for named tenants
            external = await self._conn.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM onboard.auth_group "
                    "WHERE group_name = :r AND role_type = 'external')"
                ),
                {"r": role},
            )
            if external.scalar_one():
                raise ApiError(
                    422,
                    "tenant_required_for_external_role",
                    "This role belongs to customer contacts: name the tenant (tenant_uid)",
                )
        rows = await self._conn.execute(
            text(
                'SELECT DISTINCT u.uid, u.display_name FROM onboard."user" u '
                "JOIN onboard.user_group ug ON ug.user_uid = u.uid "
                "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
                "WHERE g.group_name = :r AND g.is_active AND u.user_type = g.role_type "
                "AND u.status = 'active' "
                + (
                    "AND EXISTS (SELECT 1 FROM onboard.user_tenant ut "
                    "WHERE ut.user_uid = u.uid AND ut.tenant_uid = ANY(:t)) "
                    if wanted is not None
                    else ""
                )
                + "ORDER BY u.display_name, u.uid"
            ),
            {"r": role, **({"t": wanted} if wanted is not None else {})},
        )
        return [RoleMember(r[0], str(r[1])) for r in rows]

    async def is_staff_of_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
        self.calls.append("is_staff_of_tenant")
        found = (
            await self._conn.execute(
                text(
                    'SELECT 1 FROM onboard."user" u WHERE u.uid = :u AND u.user_type = '
                    "'internal' AND u.status = 'active' "
                    "AND EXISTS (SELECT 1 FROM onboard.user_group ug JOIN onboard.auth_group g "
                    "ON g.uid = ug.group_uid WHERE ug.user_uid = u.uid AND g.is_active) "
                    "AND EXISTS (SELECT 1 FROM onboard.user_tenant ut WHERE ut.user_uid = u.uid "
                    "AND ut.tenant_uid = :t)"
                ),
                {"u": user_uid, "t": tenant_uid},
            )
        ).first()
        return found is not None

    async def roles(self, user_uid: uuid.UUID) -> frozenset[str]:
        """The ``groups`` of ``GET /users/{uid}/access``: the active roles the staff member holds in
        the active internal tenants they belong to."""
        self.calls.append("roles")
        rows = await self._conn.execute(
            text(
                "SELECT DISTINCT g.group_name FROM onboard.auth_group g "
                "JOIN onboard.user_group ug ON ug.group_uid = g.uid "
                "WHERE ug.user_uid = :u AND g.is_active "
                "AND ug.tenant_uid IN (SELECT t.uid FROM onboard.tenant t "
                "JOIN onboard.user_tenant ut ON ut.tenant_uid = t.uid WHERE ut.user_uid = :u "
                "AND t.tenant_type = 'internal' AND t.status = 'active')"
            ),
            {"u": user_uid},
        )
        return frozenset(str(r[0]) for r in rows)

    async def permission_codes(self, user_uid: uuid.UUID) -> frozenset[str]:
        """What the user-service's ``GET /users/{uid}/access`` gives: the active permissions of the
        active roles the staff member holds in the active internal tenants they belong to."""
        self.calls.append("permission_codes")
        rows = await self._conn.execute(
            text(
                "SELECT DISTINCT p.code FROM onboard.auth_permission p "
                "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
                "JOIN onboard.auth_group g ON g.uid = gp.group_uid "
                "JOIN onboard.user_group ug ON ug.group_uid = g.uid "
                "WHERE ug.user_uid = :u AND g.is_active AND p.is_active "
                "AND ug.tenant_uid IN (SELECT t.uid FROM onboard.tenant t "
                "JOIN onboard.user_tenant ut ON ut.tenant_uid = t.uid WHERE ut.user_uid = :u "
                "AND t.tenant_type = 'internal' AND t.status = 'active')"
            ),
            {"u": user_uid},
        )
        return frozenset(str(r[0]) for r in rows)
