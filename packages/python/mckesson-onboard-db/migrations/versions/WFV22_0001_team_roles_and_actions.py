# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema and data change to the real database.

Workflow Flow v2.2: the external teams, and the action that closes a team's tasks

* ``complete_tasks`` is a new event action type: ``event_prerequisite_action_action_type_ck`` is
  replaced so it allows it (every earlier value stays).
* Two external roles are added to ``onboard.auth_group`` (``role_type`` external, active), the
  external teams of Flow v2.2: ``external.licensing_compliance`` ("Customer team: Licensing and
  compliance") and ``external.accounts_payable`` ("Customer team: Accounts payable"). They hold no
  permissions. A team's tasks are addressed to its role (an external team is an external role).
* An external user may now hold an external role through ``onboard.user_group``. Until now the
  table was staff only: ``user_group_type_ck`` (``user_type = 'internal'``) and
  ``user_group_role_type_ck`` (``role_type = 'internal'``). Both are replaced by one check,
  ``user_group_type_role_match_ck`` (``user_type = role_type``). The composite foreign keys stay:
  ``(user_uid, user_type)`` and ``(group_uid, role_type)`` pin each side to its real type, so staff
  still get only internal roles and a customer contact only external ones.

Downgrade: removes the two roles when nobody holds them (a held one stays, deactivated is not
done: the downgrade stops instead), restores the two staff-only checks (stops with a message when
an external row exists in ``user_group``, like ROLE_0001) and turns the ``complete_tasks`` rows of
``event_prerequisite_action`` away (the old check cannot hold them).

Known limit of the downgrade: the role delete is skipped for a held role, but a role an administrator
has since given permissions (``auth_group_permission``) fails with a foreign-key error; remove those
mappings first.

Re-running the upgrade data steps is safe (``ON CONFLICT`` on the role name).

Revision ID: WFV22_0001
Revises: WFRUNNER_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "WFV22_0001"
down_revision = "WFRUNNER_0001"
branch_labels = None
depends_on = None

# The list WFE_0007 left (every value the check allowed), then the new one.
_OLD = "'create_tenant', 'create_onboarding', 'create_user', 'create_account', 'record_values', 'record_decision', 'record_document', 'add_external_ref', 'record_identifier', 'record_value_check', 'restart_step', 'assign_owner'"
_NEW = _OLD + ", 'complete_tasks'"

# role -> description. Frozen copy: migrations never import application code.
_ROLES = {
    "external.licensing_compliance": "Customer team: Licensing and compliance",
    "external.accounts_payable": "Customer team: Accounts payable",
}


def _set_action_check(values: str) -> None:
    op.execute(
        "ALTER TABLE config.event_prerequisite_action DROP CONSTRAINT event_prerequisite_action_action_type_ck"
    )
    op.execute(
        "ALTER TABLE config.event_prerequisite_action ADD CONSTRAINT event_prerequisite_action_action_type_ck "
        f"CHECK (action_type IN ({values}))"
    )


def upgrade() -> None:
    bind = op.get_bind()
    _set_action_check(_NEW)
    for name, description in _ROLES.items():
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_group (group_name, description, role_type, is_active) "
                "VALUES (:n, :d, 'external', true) ON CONFLICT (group_name) DO NOTHING"
            ),
            {"n": name, "d": description},
        )
    op.execute("ALTER TABLE onboard.user_group DROP CONSTRAINT IF EXISTS user_group_type_ck")
    op.execute("ALTER TABLE onboard.user_group DROP CONSTRAINT IF EXISTS user_group_role_type_ck")
    op.execute(
        "ALTER TABLE onboard.user_group DROP CONSTRAINT IF EXISTS user_group_type_role_match_ck"
    )
    op.execute(
        "ALTER TABLE onboard.user_group ADD CONSTRAINT user_group_type_role_match_ck "
        "CHECK (user_type = role_type)"
    )


def downgrade() -> None:
    bind = op.get_bind()
    # Stop before changing anything if an external person holds an external role.
    op.execute(
        """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM onboard.user_group WHERE user_type <> 'internal' OR role_type <> 'internal') THEN
    RAISE EXCEPTION
      'Cannot downgrade WFV22_0001: a customer contact holds an external role (user_group). Remove those assignments first.';
  END IF;
END
$$
"""
    )
    op.execute(
        "ALTER TABLE onboard.user_group DROP CONSTRAINT IF EXISTS user_group_type_role_match_ck"
    )
    op.execute(
        "ALTER TABLE onboard.user_group ADD CONSTRAINT user_group_type_ck CHECK (user_type = 'internal')"
    )
    op.execute(
        "ALTER TABLE onboard.user_group ADD CONSTRAINT user_group_role_type_ck CHECK (role_type = 'internal')"
    )
    for name in _ROLES:
        bind.execute(
            sa.text(
                "DELETE FROM onboard.auth_group WHERE group_name = :n AND NOT EXISTS "
                "(SELECT 1 FROM onboard.user_group ug WHERE ug.group_uid = auth_group.uid)"
            ),
            {"n": name},
        )
    op.execute("DELETE FROM config.event_prerequisite_action WHERE action_type = 'complete_tasks'")
    _set_action_check(_OLD)
