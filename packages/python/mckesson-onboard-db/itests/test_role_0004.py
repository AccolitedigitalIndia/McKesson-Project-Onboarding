"""Migration ROLE_0004: the role sales.account_manager is renamed bd.sales_ae, in place, and so are
the workflow rows that name it (tasks, outbox rows, queues and draft workflow actions).

Author: Mehzabeen Malik
"""

# These tests downgrade and upgrade the shared test database (and restore head afterwards), so they
# need a throwaway database and a serial run; do not run them in parallel.

from __future__ import annotations

import os
import subprocess
import sys

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import MODULE_ROOT, column, scalar, sync_url

OLD, NEW = "sales.account_manager", "bd.sales_ae"
_UID = "SELECT uid FROM onboard.auth_group WHERE group_name = :g"
_CODES = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "WHERE gp.group_uid = :u ORDER BY p.code"
)


def _upgrade_head() -> subprocess.CompletedProcess[str]:
    """`alembic upgrade head` that is allowed to fail (the helper asserts success)."""
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=MODULE_ROOT,
        env={**os.environ, "DATABASE_URL": sync_url()},
        capture_output=True,
        text=True,
    )


async def test_the_role_has_its_new_key_and_the_old_one_is_gone(conn: AsyncConnection) -> None:
    assert await column(conn, _UID, g=NEW)
    assert await column(conn, _UID, g=OLD) == []
    assert (
        await scalar(conn, "SELECT role_type FROM onboard.auth_group WHERE group_name = :g", g=NEW)
        == "internal"
    )


async def before_sales_0001(c: AsyncConnection, group: str) -> list[object]:
    """The role's codes without the two SALES_0001 added: the rename is older and does not touch
    them, and the downgrade to before ROLE_0004 takes them back first."""
    uid = await scalar(c, _UID, g=group)
    skip = {"queue.view_own", "signoff.business_unit"}
    return [code for code in await column(c, _CODES, u=uid) if code not in skip]


# A draft workflow with a Sales task, a queue, a case, a task and an outbox row, all naming a role.
_IDS = {
    "customer_type": "00000000-0000-0000-0aaa-0000000a0001",
    "workflow": "00000000-0000-0000-0aaa-0000000a0002",
    "version": "00000000-0000-0000-0aaa-0000000a0003",
    "step": "00000000-0000-0000-0aaa-0000000a0004",
    "action": "00000000-0000-0000-0aaa-0000000a0005",
    "queue": "00000000-0000-0000-0aaa-0000000a0006",
    "case": "00000000-0000-0000-0aaa-0000000a0007",
    "task": "00000000-0000-0000-0aaa-0000000a0008",
    "outbox": "00000000-0000-0000-0aaa-0000000a0009",
}
_ROLES_NOW = {
    "task": "SELECT for_role FROM runtime.task WHERE uid = :u",
    "outbox": "SELECT payload ->> 'role' FROM runtime.outbox_action WHERE uid = :u",
    "queue": "SELECT array_to_string(roles, ',') FROM config.queue WHERE uid = :u",
    "action": "SELECT params ->> 'role' FROM config.workflow_step_action WHERE uid = :u",
}
_ROWS = [
    (
        "INSERT INTO config.customer_type "
        "(uid, created_by, updated_by, customer_type_key, name) "
        "VALUES (:customer_type, :s, :s, 'role_0004_test', 'ROLE_0004 test')"
    ),
    (
        "INSERT INTO config.workflow "
        "(uid, created_by, updated_by, workflow_key, name, config_scope) "
        "VALUES (:workflow, :s, :s, 'role_0004_test', 'ROLE_0004 test', 'provider')"
    ),
    (
        "INSERT INTO config.workflow_version "
        "(uid, created_by, updated_by, workflow_uid, version_no) "
        "VALUES (:version, :s, :s, :workflow, 1)"
    ),
    (
        "INSERT INTO config.workflow_step (uid, created_by, updated_by, workflow_version_uid, "
        "step_key, code, name, scope, who, done_when) "
        "VALUES (:step, :s, :s, :version, 'review', 'S01', 'Review', 'onboarding', "
        "'{system}', '{}')"
    ),
    (
        "INSERT INTO config.workflow_step_action (uid, created_by, updated_by, workflow_step_uid, "
        "action_type, params) VALUES (:action, :s, :s, :step, 'create_task', "
        "jsonb_build_object('role', CAST(:old AS text), 'user_type', 'internal'))"
    ),
    (
        "INSERT INTO config.queue (uid, created_by, updated_by, queue_key, name, roles) "
        "VALUES (:queue, :s, :s, 'role_0004_test', 'ROLE_0004 test', "
        "ARRAY[CAST(:old AS text), 'other.role'])"
    ),
    (
        "INSERT INTO runtime.onboarding_case (uid, created_by, updated_by, tenant_uid, "
        "owning_tenant_uid, opportunity_id, customer_type_uid, workflow_version_uid) "
        "VALUES (:case, :s, :s, :tenant, :owner, 'role-0004-test', :customer_type, :version)"
    ),
    (
        "INSERT INTO runtime.task (uid, created_by, updated_by, tenant_uid, onboarding_case_uid, "
        "title, for_role, for_user_type) "
        "VALUES (:task, :s, :s, :tenant, :case, 'Sales review', :old, 'internal')"
    ),
    (
        "INSERT INTO runtime.outbox_action (uid, created_by, updated_by, tenant_uid, "
        "onboarding_case_uid, action_type, payload, idempotency_key) "
        "VALUES (:outbox, :s, :s, :tenant, :case, 'create_task', "
        "jsonb_build_object('role', CAST(:old AS text), 'user_type', 'internal'), "
        "'role-0004-test')"
    ),
]


async def _roles_now(engine: AsyncEngine) -> dict[str, str | None]:
    async with engine.connect() as c:
        return {k: await scalar(c, q, u=_IDS[k]) for k, q in _ROLES_NOW.items()}


