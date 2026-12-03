# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user_tenant: a user can belong to several tenants

* New table ``onboard.user_tenant`` (user_uid, tenant_uid), one row per membership, unique per
  pair. Deleting a user removes their rows; a tenant that still has members cannot be deleted.
* Every existing user gets one row, copied from ``user.tenant_uid``.
* ``user.tenant_uid`` is dropped, with its composite foreign key ``user_tenant_fk`` and index
  ``user_tenant_idx``, and so is ``tenant_uid_type_uk`` on tenant (it existed only as the target of
  that foreign key).
* The composite key also kept internal users on the internal tenant and external users off it. A
  plain foreign key cannot, so triggers do: ``user_tenant_check_type`` rejects a row whose user and
  tenant types differ, and ``user_protect_type`` / ``tenant_protect_type`` refuse to change a
  user's or tenant's type while memberships exist (what the composite keys used to block).

The database does not require a user to have a tenant; the user-service creates the user and the
first membership together.

The downgrade refuses to run while any user has no tenant or more than one: ``user.tenant_uid``
holds exactly one. Move such users first.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_COMMON_COLUMNS = """  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  created_by     uuid,
  updated_by     uuid,
  retention_days integer"""

_UPGRADE = [
    f"""
CREATE TABLE onboard.user_tenant (
  uid        uuid NOT NULL DEFAULT gen_random_uuid(),
  user_uid   uuid NOT NULL,
  tenant_uid uuid NOT NULL,
{_COMMON_COLUMNS},
  CONSTRAINT user_tenant_pk                PRIMARY KEY (uid),
  CONSTRAINT user_tenant_pair_uk           UNIQUE (user_uid, tenant_uid),
  CONSTRAINT user_tenant_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  -- deleting a user removes their memberships
  CONSTRAINT user_tenant_user_fk           FOREIGN KEY (user_uid)
    REFERENCES onboard."user" (uid) ON DELETE CASCADE,
  -- a tenant that still has members cannot be deleted
  CONSTRAINT user_tenant_tenant_fk         FOREIGN KEY (tenant_uid)
    REFERENCES onboard.tenant (uid),
  CONSTRAINT user_tenant_created_by_fk     FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT user_tenant_updated_by_fk     FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid)
)
""",
    "CREATE INDEX user_tenant_tenant_idx ON onboard.user_tenant (tenant_uid)",
    "CREATE TRIGGER user_tenant_set_updated_at BEFORE UPDATE ON onboard.user_tenant "
    "FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()",
    # An internal user belongs only to the internal tenant, an external user never does. FOR SHARE
    # stops either type changing between this check and the commit.
    """
CREATE FUNCTION onboard.user_tenant_check_type() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  u text;
  t text;
BEGIN
  SELECT user_type INTO u FROM onboard."user" WHERE uid = NEW.user_uid FOR SHARE;
  SELECT tenant_type INTO t FROM onboard.tenant WHERE uid = NEW.tenant_uid FOR SHARE;
  IF u IS NOT NULL AND t IS NOT NULL AND u <> t THEN
    RAISE EXCEPTION 'A % user cannot belong to a % tenant', u, t
      USING ERRCODE = 'check_violation', CONSTRAINT = 'user_tenant_type_match';
  END IF;
  RETURN NEW;
END;
$$
""",
    """
CREATE TRIGGER user_tenant_check_type
  BEFORE INSERT OR UPDATE OF user_uid, tenant_uid ON onboard.user_tenant
  FOR EACH ROW EXECUTE FUNCTION onboard.user_tenant_check_type()
""",
    # The composite keys used to block a type change while memberships existed; these do now.
    """
CREATE FUNCTION onboard.user_protect_type() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM onboard.user_tenant WHERE user_uid = OLD.uid) THEN
    RAISE EXCEPTION 'A user with tenant memberships cannot change type'
      USING ERRCODE = 'check_violation', CONSTRAINT = 'user_tenant_type_match';
  END IF;
  RETURN NEW;
END;
$$
""",
    """
CREATE TRIGGER user_protect_type
  BEFORE UPDATE OF user_type ON onboard."user"
  FOR EACH ROW WHEN (OLD.user_type IS DISTINCT FROM NEW.user_type)
  EXECUTE FUNCTION onboard.user_protect_type()
""",
    """
CREATE FUNCTION onboard.tenant_protect_type() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM onboard.user_tenant WHERE tenant_uid = OLD.uid) THEN
    RAISE EXCEPTION 'A tenant with members cannot change type'
      USING ERRCODE = 'check_violation', CONSTRAINT = 'user_tenant_type_match';
  END IF;
  RETURN NEW;
END;
$$
""",
    """
CREATE TRIGGER tenant_protect_type
  BEFORE UPDATE OF tenant_type ON onboard.tenant
  FOR EACH ROW WHEN (OLD.tenant_type IS DISTINCT FROM NEW.tenant_type)
  EXECUTE FUNCTION onboard.tenant_protect_type()
""",
    # Every existing user keeps the tenant they have today.
    "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) "
    'SELECT uid, tenant_uid FROM onboard."user"',
    'ALTER TABLE onboard."user" DROP CONSTRAINT user_tenant_fk',
    "DROP INDEX onboard.user_tenant_idx",
    'ALTER TABLE onboard."user" DROP COLUMN tenant_uid',
    "ALTER TABLE onboard.tenant DROP CONSTRAINT tenant_uid_type_uk",
]

_DOWNGRADE = [
    """
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM onboard."user" u
    WHERE (SELECT count(*) FROM onboard.user_tenant ut WHERE ut.user_uid = u.uid) <> 1
  ) THEN
    RAISE EXCEPTION
      'Cannot downgrade 0005: some users have no tenant or more than one. '
      'Give each user exactly one tenant first.';
  END IF;
END
$$
""",
    "ALTER TABLE onboard.tenant ADD CONSTRAINT tenant_uid_type_uk UNIQUE (uid, tenant_type)",
    'ALTER TABLE onboard."user" ADD COLUMN tenant_uid uuid',
    'UPDATE onboard."user" u SET tenant_uid = ut.tenant_uid '
    "FROM onboard.user_tenant ut WHERE ut.user_uid = u.uid",
    'ALTER TABLE onboard."user" ALTER COLUMN tenant_uid SET NOT NULL',
    'ALTER TABLE onboard."user" ADD CONSTRAINT user_tenant_fk FOREIGN KEY (tenant_uid, user_type) '
    "REFERENCES onboard.tenant (uid, tenant_type)",
    'CREATE INDEX user_tenant_idx ON onboard."user" (tenant_uid)',
    'DROP TRIGGER user_protect_type ON onboard."user"',
    "DROP TRIGGER tenant_protect_type ON onboard.tenant",
    "DROP FUNCTION onboard.user_protect_type()",
    "DROP FUNCTION onboard.tenant_protect_type()",
    "DROP TABLE onboard.user_tenant",  # takes its triggers with it
    "DROP FUNCTION onboard.user_tenant_check_type()",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
