"""Database migration (Alembic), not a test: applies this change to the real database.

onboard.auth_group: the six McKesson staff roles

Adds the staff roles of the internal app as portal roles, named by the same stable keys as
``StaffRole`` in onboard-schemas (and ``StaffRoleEnum`` in @onboard/api-types), so the admin
screen can assign them and the Command Center can read them. The keys are frozen here
(migrations never import app code). The admin role stays ``portal.admin`` (migration 0008).

Roles do not inherit from each other: a role may do what its own permissions allow. The
Team Lead carries everything the Specialist does through its own mapping.

* Every role gets ``onboarding.view``.
* Onboarding Specialist and Onboarding Team Lead also get ``onboarding.review``.
* Anything further waits for the per-role dashboards (the team can change it from the admin
  screen).

The inserts are guarded (``ON CONFLICT DO NOTHING``), so a role or mapping an admin already made
is kept. The downgrade removes the six roles, their permission mappings and anyone's assignment
to them.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

# role key -> (description, permission codes). Frozen copy of StaffRole and its labels.
_ROLES: dict[str, tuple[str, list[str]]] = {
    "onboarding_specialist": ("Onboarding Specialist", ["onboarding.view", "onboarding.review"]),
    "onboarding_team_lead": ("Onboarding Team Lead", ["onboarding.view", "onboarding.review"]),
    "sales_account_manager": ("Sales / Account Manager", ["onboarding.view"]),
    "credit_underwriting": ("Credit / Underwriting", ["onboarding.view"]),
    "gpo_specialist": ("GPO Specialist", ["onboarding.view"]),
    "mdm_specialist": ("MDM Specialist", ["onboarding.view"]),
}


def upgrade() -> None:
    bind = op.get_bind()
    for name, (description, codes) in _ROLES.items():
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_group (group_name, description) VALUES (:n, :d) "
                "ON CONFLICT (group_name) DO NOTHING"
            ),
            {"n": name, "d": description},
        )
        for code in codes:
            bind.execute(
                sa.text(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                    "WHERE g.group_name = :n AND p.code = :c "
                    "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
                ),
                {"n": name, "c": code},
            )


def downgrade() -> None:
    bind = op.get_bind()
    names = {"names": list(_ROLES)}
    # A role that is still assigned cannot be deleted (user_group_group_fk): drop the assignments.
    bind.execute(
        sa.text(
            "DELETE FROM onboard.user_group WHERE group_uid IN "
            "(SELECT uid FROM onboard.auth_group WHERE group_name = ANY(:names))"
        ),
        names,
    )
    # The permission mappings go with the role (auth_group_permission_group_fk cascades).
    bind.execute(sa.text("DELETE FROM onboard.auth_group WHERE group_name = ANY(:names)"), names)
