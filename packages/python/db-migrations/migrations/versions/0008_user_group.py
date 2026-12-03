# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user_group replaces onboard.user_permission (staff roles are assigned in the portal)

Internal staff sign in with their McKesson login and nothing else: Okta sends no roles or groups.
An admin assigns each person's role (an ``auth_group``) in the portal's own admin screen, and the
roles and the permissions they carry are the portal's own.

* ``user_permission`` (a permission granted straight to a user) is dropped. Its rows cannot be
  turned into role assignments, so they are discarded; the downgrade recreates the empty table.
* New ``onboard.user_group`` (user_uid, group_uid, tenant_uid): one row per role a person holds in
  a tenant, unique per triple. The (user, tenant) pair must be a real ``user_tenant`` membership
  and the user must be internal (staff only). Deleting a user or a membership removes their
  assignments; a group that is still assigned cannot be deleted (deactivate it instead).
* ``user_internal_email_idx``: one internal user per email (case-insensitive). Staff are matched
  by email at sign-in, so two rows for one address would be ambiguous. The migration stops with a
  message if duplicates already exist.
* Seeds a few test roles and permissions (the team can change them from the admin screen).
* Bootstrap admin: when the environment variable ``BOOTSTRAP_ADMIN_EMAIL`` is set, that person is
  created as an internal user (if missing), linked to the internal tenant and given the
  ``portal.admin`` role, so somebody can open the admin screen. When it is unset this step is
  skipped. The seed and bootstrap inserts are guarded (safe if the data exists); the DDL is not,
  Alembic runs it once. Unset the variable after the first deploy.

Revision ID: 0008
Revises: 0007
"""

import os

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

# Frozen copy of the reserved internal tenant uid (migrations never import app code).
_INTERNAL_TENANT = "00000000-0000-0000-0000-000000000001"

_COMMON_COLUMNS = """  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  created_by     uuid,
  updated_by     uuid,
  retention_days integer"""

_PERMISSIONS = [
    ("roles.manage", "Create and change roles, their permissions and who holds them"),
    ("onboarding.view", "View onboarding cases"),
    ("onboarding.review", "Review and decide onboarding cases"),
    ("rules.edit", "Edit onboarding rules"),
]

# role -> permission codes
_GROUPS = {
    "portal.admin": ("Portal administrator", [p[0] for p in _PERMISSIONS]),
    "onboarding.reviewer": ("Reviews onboarding cases", ["onboarding.view", "onboarding.review"]),
    "onboarding.viewer": ("Read-only access to cases", ["onboarding.view"]),
}

_UPGRADE = [
    "DROP TABLE onboard.user_permission",
    f"""
CREATE TABLE onboard.user_group (
  uid        uuid NOT NULL DEFAULT gen_random_uuid(),
  user_uid   uuid NOT NULL,
  group_uid  uuid NOT NULL,
  tenant_uid uuid NOT NULL,
  user_type  text NOT NULL DEFAULT 'internal',
{_COMMON_COLUMNS},
  CONSTRAINT user_group_pk                PRIMARY KEY (uid),
  CONSTRAINT user_group_triple_uk         UNIQUE (user_uid, group_uid, tenant_uid),
  CONSTRAINT user_group_type_ck           CHECK (user_type = 'internal'),
  CONSTRAINT user_group_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  -- staff only: the composite key pins the user's type to internal
  CONSTRAINT user_group_user_fk           FOREIGN KEY (user_uid, user_type)
    REFERENCES onboard."user" (uid, user_type) ON DELETE CASCADE,
  -- the user must belong to the tenant
  CONSTRAINT user_group_membership_fk     FOREIGN KEY (user_uid, tenant_uid)
    REFERENCES onboard.user_tenant (user_uid, tenant_uid) ON DELETE CASCADE,
  -- no cascade: a group that is still assigned cannot be deleted, deactivate it instead
  CONSTRAINT user_group_group_fk          FOREIGN KEY (group_uid) REFERENCES onboard.auth_group (uid),
  CONSTRAINT user_group_created_by_fk     FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT user_group_updated_by_fk     FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid)
)
""",
    "CREATE INDEX user_group_group_idx  ON onboard.user_group (group_uid)",
    "CREATE INDEX user_group_tenant_idx ON onboard.user_group (tenant_uid)",
    "CREATE TRIGGER user_group_set_updated_at BEFORE UPDATE ON onboard.user_group "
    "FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()",
    """
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM onboard."user" WHERE user_type = 'internal'
    GROUP BY lower(email) HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION
      'Cannot apply 0008: two internal users share an email. Merge or remove the duplicates first.';
  END IF;
END
$$
""",
    "CREATE UNIQUE INDEX user_internal_email_idx ON onboard.\"user\" (lower(email)) "
    "WHERE user_type = 'internal'",
]

_DOWNGRADE = [
    "DROP INDEX onboard.user_internal_email_idx",
    "DROP TABLE onboard.user_group",
    f"""
CREATE TABLE onboard.user_permission (
  uid            uuid NOT NULL DEFAULT gen_random_uuid(),
  user_uid       uuid NOT NULL,
  permission_uid uuid NOT NULL,
  user_type      text NOT NULL DEFAULT 'internal',
{_COMMON_COLUMNS},
  CONSTRAINT user_permission_pk                PRIMARY KEY (uid),
  CONSTRAINT user_permission_pair_uk           UNIQUE (user_uid, permission_uid),
  CONSTRAINT user_permission_type_ck           CHECK (user_type = 'internal'),
  CONSTRAINT user_permission_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT user_permission_user_fk           FOREIGN KEY (user_uid, user_type)
    REFERENCES onboard."user" (uid, user_type) ON DELETE CASCADE,
  CONSTRAINT user_permission_permission_fk     FOREIGN KEY (permission_uid)
    REFERENCES onboard.auth_permission (uid),
  CONSTRAINT user_permission_created_by_fk     FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT user_permission_updated_by_fk     FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid)
)
""",
    "CREATE INDEX user_permission_permission_idx ON onboard.user_permission (permission_uid)",
    "CREATE TRIGGER user_permission_set_updated_at BEFORE UPDATE ON onboard.user_permission "
    "FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()",
]


def _seed_roles(bind: sa.engine.Connection) -> None:
    for code, description in _PERMISSIONS:
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_permission (code, description) VALUES (:c, :d) "
                "ON CONFLICT (code) DO NOTHING"
            ),
            {"c": code, "d": description},
        )
    for name, (description, codes) in _GROUPS.items():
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


def _bootstrap_admin(bind: sa.engine.Connection) -> None:
    email = (os.environ.get("BOOTSTRAP_ADMIN_EMAIL") or "").strip()
    if not email:
        return
    user_uid = bind.execute(
        sa.text(
            "SELECT uid FROM onboard.\"user\" "
            "WHERE user_type = 'internal' AND lower(email) = lower(:e)"
        ),
        {"e": email},
    ).scalar()
    if user_uid is None:
        user_uid = bind.execute(
            sa.text(
                "INSERT INTO onboard.\"user\" (user_type, email, display_name, status) "
                "VALUES ('internal', :e, :n, 'active') RETURNING uid"
            ),
            {"e": email, "n": email.split("@")[0]},
        ).scalar()
    bind.execute(
        sa.text(
            "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t) "
            "ON CONFLICT (user_uid, tenant_uid) DO NOTHING"
        ),
        {"u": user_uid, "t": _INTERNAL_TENANT},
    )
    bind.execute(
        sa.text(
            "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
            "SELECT :u, g.uid, :t FROM onboard.auth_group g WHERE g.group_name = 'portal.admin' "
            "ON CONFLICT (user_uid, group_uid, tenant_uid) DO NOTHING"
        ),
        {"u": user_uid, "t": _INTERNAL_TENANT},
    )


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)
    bind = op.get_bind()
    _seed_roles(bind)
    _bootstrap_admin(bind)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
