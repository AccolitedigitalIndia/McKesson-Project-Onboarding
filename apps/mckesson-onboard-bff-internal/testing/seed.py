"""Test data for the permission matrix: groups, permissions and the mapping between them.

Loaded by the `engine` fixture in conftest.py. It is test data, not application data, so
it lives here and is rebuilt for every test.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

# group name -> permission codes it grants
MATRIX: dict[str, list[str]] = {
    "Specialist": ["case.view", "case.update", "case.legacy"],  # case.legacy is inactive
    "TeamLead": ["case.view", "case.update", "case.assign"],
    "Admin": ["case.view", "case.update", "case.assign", "user.manage"],
    "NoActions": [],  # an active group that grants nothing
    "Retired": ["case.view"],  # an inactive group
}
INACTIVE_GROUPS = {"Retired"}
INACTIVE_PERMISSIONS = {"case.legacy"}


async def seed_permission_matrix(conn: AsyncConnection) -> None:
    for group in MATRIX:
        await conn.execute(
            text(
                "INSERT INTO onboard.auth_group (group_name, role_type, is_active) "
                "VALUES (:n, 'internal', :a)"
            ),
            {"n": group, "a": group not in INACTIVE_GROUPS},
        )
    for code in sorted({c for codes in MATRIX.values() for c in codes}):
        await conn.execute(
            text("INSERT INTO onboard.auth_permission (code, is_active) VALUES (:c, :a)"),
            {"c": code, "a": code not in INACTIVE_PERMISSIONS},
        )
    for group, codes in MATRIX.items():
        for code in codes:
            await conn.execute(
                text(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                    "WHERE g.group_name = :g AND p.code = :c"
                ),
                {"g": group, "c": code},
            )
