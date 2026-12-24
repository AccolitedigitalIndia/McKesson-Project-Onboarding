"""Database migration (Alembic), not a test: applies this data change to the real database.

Rename the role key sales.account_manager to bd.sales_ae

The role: only ``onboard.auth_group.group_name`` changes, on the same row: its ``uid`` stays, so
everyone who holds the role (``user_group``) and every permission it holds
(``auth_group_permission``) keep it. Its description, type and ``is_active`` are left as they are.

The workflow engine keeps role keys as text, with no foreign key to the role, so the same rename is
applied where it names the role:

* ``runtime.task.for_role``: every task, open or done, so the Sales tasks reach the people who hold
  the renamed role;
* ``runtime.outbox_action.payload ->> 'role'``: a ``create_task`` row not sent yet makes its task
  with the new key (sent rows are renamed too, so the history reads the same);
* ``config.queue.roles``;
* ``config.workflow_step_action.params ->> 'role'`` of a **draft** workflow version only.

An approved, published or retired workflow version cannot change (the database refuses it, and its
snapshot is checksummed), so the published onboarding_v2 version 1 (``WFR_0001``) still names
``sales.account_manager`` in three ``create_task`` actions. The engine translates a renamed key
when it builds a task (``RENAMED_ROLES`` in ``workflow_engine.actions``), so those tasks are made
for ``bd.sales_ae``; the next workflow release can name ``bd.sales_ae`` itself.

The upgrade stops, with a message, if there is no role ``sales.account_manager`` to rename or if
both ``sales.account_manager`` and ``bd.sales_ae`` exist (``group_name`` is unique, and merging two
roles is not this migration's job). Run on a database that already has ``bd.sales_ae`` and no
``sales.account_manager`` (a second run), it changes nothing. The downgrade renames it back, with
the same checks in the other direction, and the same workflow rows (draft versions only).

The application reads roles by this key (the staff roles in the shared schemas, the permission
matrix, the mock staff and the dashboard routes) and uses ``bd.sales_ae`` from the same change as
this migration: deploy the two together. The older migrations' frozen copies (ROLE_0001, ROLE_0002,
ROLE_0003, CCD_0002) and the frozen workflow release keep the name they ran with.

The revision id has the ROLE prefix so it never collides with a revision of another branch. If
another branch is merged first, point ``CCD_0002``'s ``down_revision`` at that branch's head (a
one-line change); this one follows CCD_0002.

Author: Mehzabeen Malik

Revision ID: ROLE_0004
Revises: CCD_0002
"""

from alembic import op

revision = "ROLE_0004"
down_revision = "CCD_0002"
branch_labels = None
depends_on = None

_OLD = "sales.account_manager"
_NEW = "bd.sales_ae"


def _rename(old: str, new: str) -> None:
    # Both names are constants of this file, never input, so they are written into the statement.
    op.execute(
        f"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM onboard.auth_group WHERE group_name = '{new}') THEN
    IF EXISTS (SELECT 1 FROM onboard.auth_group WHERE group_name = '{old}') THEN
      RAISE EXCEPTION 'Cannot rename role {old} to {new}: both roles exist';
    END IF;
    RETURN; -- already renamed
  END IF;
  IF NOT EXISTS (SELECT 1 FROM onboard.auth_group WHERE group_name = '{old}') THEN
    RAISE EXCEPTION 'Cannot rename role {old} to {new}: there is no role {old}';
  END IF;
  UPDATE onboard.auth_group SET group_name = '{new}' WHERE group_name = '{old}';
END
$$
"""
    )
    # The workflow engine's copies of the key (text, no foreign key to the role).
    op.execute(f"UPDATE runtime.task SET for_role = '{new}' WHERE for_role = '{old}'")
    op.execute(
        "UPDATE runtime.outbox_action "
        f"SET payload = jsonb_set(payload, '{{role}}', to_jsonb('{new}'::text)) "
        f"WHERE action_type = 'create_task' AND payload ->> 'role' = '{old}'"
    )
    op.execute(
        f"UPDATE config.queue SET roles = array_replace(roles, '{old}', '{new}') "
        f"WHERE '{old}' = ANY (roles)"
    )
    # Only a draft version may change; a published one keeps its key (see the docstring).
    op.execute(
        "UPDATE config.workflow_step_action a "
        f"SET params = jsonb_set(a.params, '{{role}}', to_jsonb('{new}'::text)) "
        "FROM config.workflow_step s "
        "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
        "WHERE s.uid = a.workflow_step_uid AND v.status = 'draft' "
        f"AND a.action_type = 'create_task' AND a.params ->> 'role' = '{old}'"
    )


def upgrade() -> None:
    _rename(_OLD, _NEW)


def downgrade() -> None:
    _rename(_NEW, _OLD)
