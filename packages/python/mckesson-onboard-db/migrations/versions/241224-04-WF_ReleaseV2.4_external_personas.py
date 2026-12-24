# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

External personas for Flow v2.4 (proposed, pending product sign-off)

Three external roles are added to ``onboard.auth_group`` (``role_type`` external, active), one per
person who may sign a packet but who is not an intake team:

* ``external.business_operations``: Business operations; may sign the GPO packet.
* ``external.credit_signatory``: Credit authorized signatory; may sign the Credit packet.
* ``external.gpo_signatory``: GPO / manufacturer authorized signatory; may sign the GPO packet.

Two permission codes are created (descriptions below):

* ``task.complete_own``: finish a task that is assigned to the caller.
* ``document.sign``: sign, or mark as signed, a packet. The permission does not say which packet:
  who may sign the Credit packet and who may sign the GPO packet is decided by the people named on
  each signing task (Credit: primary, accounts payable, credit signatory; GPO: primary, business
  operations, GPO signatory), not by the permission.

The seven customer roles then get these permissions (``ON CONFLICT DO NOTHING``, so a mapping that
exists is left as it is). ``onboarding.view``, ``access.send_invitation`` and ``document.upload``
already exist; only the mappings are new.

==================================  ===============  ===================  ===============  ==================  =============
role                                onboarding.view  access.send_invit.   document.upload  task.complete_own   document.sign
==================================  ===============  ===================  ===============  ==================  =============
primary                             yes              yes (kept)           yes              yes                 yes
secondary                           yes              yes (kept)           yes              yes                 no
external.licensing_compliance       no               no                   yes              yes                 no
external.accounts_payable           no               no                   yes              yes                 yes
external.business_operations        no               no                   no               yes                 yes
external.credit_signatory           no               no                   no               yes                 yes
external.gpo_signatory              no               no                   no               yes                 yes
==================================  ===============  ===================  ===============  ==================  =============

What this changes for people: for now only the ``primary`` and ``secondary`` mappings take effect.
``mckesson_db.access.load_permission_codes`` gives an external user the permissions of the
``primary`` or ``secondary`` group only (chosen from ``user_addon_info.is_primary``) and does not
read ``user_group`` roles, so the mappings of the five other customer roles
(``external.licensing_compliance``, ``external.accounts_payable`` and the three new roles) are
stored but not read: a member of one of those roles gets no permission and no session, as before.
They take effect when a later change makes the loader read an external user's ``user_group`` roles.
Nothing enforces ``task.complete_own`` or ``document.sign`` yet (no route checks them), and the
upload route still checks only the tenant scope, so no route behaves differently until a later
change declares them.

The permissions, the three roles and the mappings are proposed with the product and UI teams; the
matrix is not signed off yet. The roles are not used by the workflow yet either: Flow v2.4 does not
address a task to them.

The migration stops, naming what is missing, if ``onboarding.view``, ``access.send_invitation``,
``document.upload`` or one of the four existing customer roles is not there. Every insert is
guarded, so running it twice changes nothing.

Downgrade: removes exactly the mappings above, deletes the three roles unless a person holds one
(then it stops, naming the role), and deletes the two new permissions. ``access.send_invitation``
for ``primary`` and ``secondary`` is not touched (earlier revisions own it).

Revision ID: 241224-04-WF_ReleaseV2.4
Revises: DEDUPE_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "241224-04-WF_ReleaseV2.4"
down_revision = "DEDUPE_0001"
branch_labels = None
depends_on = None

# New role -> description. Frozen copy: migrations never import application code.
_NEW_ROLES = {
    "external.business_operations": "Customer contact: Business operations (may sign the GPO packet)",
    "external.credit_signatory": "Customer contact: Credit authorized signatory (may sign the Credit packet)",
    "external.gpo_signatory": "Customer contact: GPO / manufacturer authorized signatory (may sign the GPO packet)",
}

# New permission -> description.
_NEW_PERMISSIONS = {
    "task.complete_own": "Finish a task that is assigned to the caller",
    "document.sign": "Sign, or mark as signed, a packet named on the caller's signing task",
}

# Permissions and roles that must already exist.
_EXISTING_CODES = ["onboarding.view", "access.send_invitation", "document.upload"]
_EXISTING_ROLES = [
    "primary",
    "secondary",
    "external.licensing_compliance",
    "external.accounts_payable",
]

# role -> the permissions this revision maps to it (access.send_invitation is not listed: earlier
# revisions gave it to primary and secondary, and nothing here adds it elsewhere).
_MAPPINGS: dict[str, list[str]] = {
    "primary": ["onboarding.view", "document.upload", "task.complete_own", "document.sign"],
    "secondary": ["onboarding.view", "document.upload", "task.complete_own"],
    "external.licensing_compliance": ["document.upload", "task.complete_own"],
    "external.accounts_payable": ["document.upload", "task.complete_own", "document.sign"],
    "external.business_operations": ["task.complete_own", "document.sign"],
    "external.credit_signatory": ["task.complete_own", "document.sign"],
    "external.gpo_signatory": ["task.complete_own", "document.sign"],
}


def upgrade() -> None:
    bind = op.get_bind()
    codes = ", ".join(f"'{c}'" for c in _EXISTING_CODES)
    roles = ", ".join(f"'{r}'" for r in _EXISTING_ROLES)
    op.execute(
        f"""
DO $$
DECLARE missing text;
BEGIN
  SELECT string_agg(c, ', ') INTO missing FROM unnest(ARRAY[{codes}]) AS c
  WHERE NOT EXISTS (SELECT 1 FROM onboard.auth_permission p WHERE p.code = c);
  IF missing IS NOT NULL THEN
    RAISE EXCEPTION 'Cannot apply 241224-04-WF_ReleaseV2.4: missing permission(s): %', missing;
  END IF;
  SELECT string_agg(r, ', ') INTO missing FROM unnest(ARRAY[{roles}]) AS r
  WHERE NOT EXISTS (
    SELECT 1 FROM onboard.auth_group g WHERE g.group_name = r AND g.is_active
  );
  IF missing IS NOT NULL THEN
    RAISE EXCEPTION 'Cannot apply 241224-04-WF_ReleaseV2.4: missing or inactive role(s): %', missing;
  END IF;
END
$$
"""
    )
    for name, description in _NEW_ROLES.items():
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_group (group_name, description, role_type, is_active) "
                "VALUES (:n, :d, 'external', true) ON CONFLICT (group_name) DO NOTHING"
            ),
            {"n": name, "d": description},
        )
    for code, description in _NEW_PERMISSIONS.items():
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_permission (code, description) VALUES (:c, :d) "
                "ON CONFLICT (code) DO NOTHING"
            ),
            {"c": code, "d": description},
        )
    for role, role_codes in _MAPPINGS.items():
        for code in role_codes:
            bind.execute(
                sa.text(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                    "WHERE g.group_name = :n AND p.code = :c "
                    "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
                ),
                {"n": role, "c": code},
            )


def downgrade() -> None:
    bind = op.get_bind()
    # Stop before changing anything if a person holds one of the new roles.
    held = [
        row[0]
        for row in bind.execute(
            sa.text(
                "SELECT DISTINCT g.group_name FROM onboard.user_group ug "
                "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
                "WHERE g.group_name = ANY(:roles)"
            ),
            {"roles": list(_NEW_ROLES)},
        )
    ]
    if held:
        raise RuntimeError(
            "Cannot downgrade 241224-04-WF_ReleaseV2.4: a customer contact holds "
            + ", ".join(sorted(held))
            + " (user_group). Remove those assignments first."
        )
    for role, role_codes in _MAPPINGS.items():
        bind.execute(
            sa.text(
                "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
                "(SELECT uid FROM onboard.auth_group WHERE group_name = :n) "
                "AND permission_uid IN (SELECT uid FROM onboard.auth_permission WHERE code = ANY(:codes))"
            ),
            {"n": role, "codes": role_codes},
        )
    # A role an administrator has since mapped to another permission would fail the delete with a
    # foreign-key error: remove those mappings first.
    bind.execute(
        sa.text("DELETE FROM onboard.auth_group WHERE group_name = ANY(:roles)"),
        {"roles": list(_NEW_ROLES)},
    )
    bind.execute(
        sa.text("DELETE FROM onboard.auth_permission WHERE code = ANY(:codes)"),
        {"codes": list(_NEW_PERMISSIONS)},
    )
