# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

Sales / Account Manager replaces Credit / Underwriting Team Lead in the permission matrix (MPL-943)

The Command Center has a dashboard for six staff roles. Sales / Account Manager is one of them and
Credit / Underwriting Team Lead is not, so the matrix of 0011 (still PROPOSED) changes by one role:

* ``sales.account_manager`` is added with ``queue.view_own`` (their own accounts' cases). The
  code for "Start onboarding" (``case.release``) comes with CCD_0002.
* ``credit.team_lead`` is retired: its permissions are removed and it is made inactive. Its row is
  deleted unless a person still holds it (deleting it would fail); a kept row grants nothing,
  because an inactive role counts for nothing. Nobody is moved to another role: an administrator
  reassigns them.

  Anyone who still holds ``credit.team_lead`` loses every permission it gave them (including the
  customer list in the customer API) until an administrator gives them another role. The upgrade
  counts those people and logs a WARNING with the number (never who), so a run that locks staff
  out says so in its output. It does not stop: the role is retired on purpose.

Every statement is guarded, so it is safe to run on a database that already holds some of it.

Downgrade puts ``credit.team_lead`` back (active, with the permissions 0011 gave it) and removes
``sales.account_manager``: its permissions always, its row unless a person still holds it.

The readable source is the permission_matrix module of the models package; a test keeps that
module equal to 0011's frozen copy with this change applied.

The ``CCD_`` prefix (Command Center Dashboard) keeps this revision id from clashing with another
team's numbered migration; it was ``0012`` before it was merged anywhere.

This runs after MTIS_0001 (internal tenants), which was merged first and is already applied where
dev is deployed. MTIS_0001 copies each staff member's roles into Provider Solutions, so a person
who held ``credit.team_lead`` holds it in both tenants; the count below is of people, not rows.

Revision ID: CCD_0001
Revises: MTIS_0001
"""

import logging

import sqlalchemy as sa
from alembic import op

log = logging.getLogger("alembic.runtime.migration")

revision = "CCD_0001"
down_revision = "MTIS_0001"
branch_labels = None
depends_on = None

# role -> (description, permission codes)
_ADDED_ROLES = {
    "sales.account_manager": ("Sales / Account Manager", ["queue.view_own"]),
}
_REMOVED_ROLES = {
    "credit.team_lead": (
        "Credit / Underwriting Team Lead",
        [
            "queue.view_own",
            "queue.view_team",
            "signoff.business_unit",
            "task.reassign",
            "validation.override",
            "case.view_cross_team",
        ],
    ),
}

_DELETE_MAPPINGS = (
    "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
    "(SELECT uid FROM onboard.auth_group WHERE group_name = :n)"
)
_DELETE_UNHELD_GROUP = (
    "DELETE FROM onboard.auth_group WHERE group_name = :n AND NOT EXISTS "
    "(SELECT 1 FROM onboard.user_group ug WHERE ug.group_uid = auth_group.uid)"
)
_ADD_MAPPING = (
    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
    "WHERE g.group_name = :n AND p.code = :c "
    "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
)


def _add(bind: sa.Connection, roles: dict[str, tuple[str, list[str]]]) -> None:
    for name, (description, codes) in roles.items():
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_group (group_name, description) VALUES (:n, :d) "
                "ON CONFLICT (group_name) DO UPDATE SET is_active = true"
            ),
            {"n": name, "d": description},
        )
        for code in codes:
            bind.execute(sa.text(_ADD_MAPPING), {"n": name, "c": code})


_COUNT_HOLDERS = (
    "SELECT count(DISTINCT ug.user_uid) FROM onboard.user_group ug "
    "JOIN onboard.auth_group g ON g.uid = ug.group_uid WHERE g.group_name = :n"
)


def _remove(bind: sa.Connection, roles: dict[str, tuple[str, list[str]]]) -> None:
    # Emitting SQL (`alembic upgrade --sql`) runs no query, so there is nothing to count: the
    # script's reader checks for holders with _COUNT_HOLDERS before applying it.
    offline = op.get_context().as_sql
    for name in roles:
        holders = 0 if offline else bind.execute(sa.text(_COUNT_HOLDERS), {"n": name}).scalar() or 0
        if holders:
            # Ids and emails are never logged: the number is enough to act on.
            log.warning(
                "role_retired_with_holders role=%s holders=%d: they keep the role, inactive and "
                "with no permissions, until an administrator gives them another one",
                name,
                holders,
            )
        bind.execute(sa.text(_DELETE_MAPPINGS), {"n": name})
        # A role somebody still holds keeps its row, inactive and with no permissions.
        bind.execute(
            sa.text("UPDATE onboard.auth_group SET is_active = false WHERE group_name = :n"),
            {"n": name},
        )
        bind.execute(sa.text(_DELETE_UNHELD_GROUP), {"n": name})


def upgrade() -> None:
    bind = op.get_bind()
    _add(bind, _ADDED_ROLES)
    _remove(bind, _REMOVED_ROLES)


def downgrade() -> None:
    bind = op.get_bind()
    _add(bind, _REMOVED_ROLES)
    _remove(bind, _ADDED_ROLES)
