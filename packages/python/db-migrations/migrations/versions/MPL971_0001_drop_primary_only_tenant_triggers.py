# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

Any external user may belong to several tenants: drops the "only a primary user" rule

MTIS_0001 added two triggers that shared the constraint name ``user_tenant_primary_only``:

* ``user_tenant_check_primary`` (on ``user_tenant``) refused a second tenant for an external user
  who is not primary;
* ``user_addon_info_protect_primary`` (on ``user_addon_info``) refused to clear ``is_primary`` while
  the user had several tenants.

A customer contact can work for several sites (a primary contact adding another site, MPL-971), and
an administrator may need to give any contact a further tenant, primary or not, so the first trigger
is removed on the owner's decision. The second only existed to keep the first one true, so it goes
with it. Who may give a contact a tenant is unchanged: only an administrator (ADR-0008 D6). ``is_primary`` stays what it
was: a flag on ``user_addon_info`` that says who leads an onboarding. It no longer limits tenants.

Nothing else changes: ``user_tenant_check_type`` (a user belongs to tenants of its own type) and the
unique pair (``user_tenant_pair_uk``) still hold. Existing rows are untouched.

The downgrade puts both triggers back, exactly as MTIS_0001 created them. It refuses to run while a
customer user who is not primary (no ``user_addon_info`` row counts as not primary) belongs to more
than one tenant (the ``UNASSIGNED`` placeholder does not count): the restored rule would reject
every later update of those rows, so fix the data first (remove the extra tenants, or make the user
primary).

Revision ID: MPL971_0001
Revises: MTIS_0001
"""

from alembic import op

revision = "MPL971_0001"
down_revision = "MTIS_0001"
branch_labels = None
depends_on = None

# Frozen copy of the placeholder tenant uid (migrations never import application code).
_UNASSIGNED = "00000000-0000-0000-0000-000000000002"

_UPGRADE = [
    "DROP TRIGGER IF EXISTS user_addon_info_protect_primary ON onboard.user_addon_info",
    "DROP FUNCTION IF EXISTS onboard.user_addon_info_protect_primary()",
    "DROP TRIGGER IF EXISTS user_tenant_check_primary ON onboard.user_tenant",
    "DROP FUNCTION IF EXISTS onboard.user_tenant_check_primary()",
]

# The two triggers as MTIS_0001 created them (a user with no user_addon_info row counts as not
# primary; UNASSIGNED, where invited users wait, is not counted).
_DOWNGRADE = [
    # Stop first if the data already breaks the rule that comes back (as 0004, 0005 and MTIS_0001
    # do for theirs): a trigger does not check the rows that exist, only the next write to them.
    f"""
DO $$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM onboard.user_tenant ut
    JOIN onboard."user" u ON u.uid = ut.user_uid
    WHERE u.user_type = 'external'
      AND ut.tenant_uid <> '{_UNASSIGNED}'
      AND NOT COALESCE(
        (SELECT a.is_primary FROM onboard.user_addon_info a WHERE a.user_uid = ut.user_uid), false
      )
    GROUP BY ut.user_uid
    HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION
      'Cannot downgrade MPL971_0001: some customer users who are not primary belong to several '
      'tenants. Remove the extra tenants, or make those users primary, first.';
  END IF;
END
$$
""",
    f"""
CREATE FUNCTION onboard.user_tenant_check_primary() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  u text;
  p boolean;
BEGIN
  IF NEW.tenant_uid = '{_UNASSIGNED}' THEN
    RETURN NEW;
  END IF;
  SELECT user_type INTO u FROM onboard."user" WHERE uid = NEW.user_uid FOR SHARE;
  IF u IS DISTINCT FROM 'external' THEN
    RETURN NEW;
  END IF;
  SELECT is_primary INTO p FROM onboard.user_addon_info WHERE user_uid = NEW.user_uid FOR SHARE;
  IF COALESCE(p, false) THEN
    RETURN NEW;
  END IF;
  IF EXISTS (
    SELECT 1 FROM onboard.user_tenant
    WHERE user_uid = NEW.user_uid AND tenant_uid <> '{_UNASSIGNED}' AND uid IS DISTINCT FROM NEW.uid
  ) THEN
    RAISE EXCEPTION 'Only a primary external user can belong to more than one tenant'
      USING ERRCODE = 'check_violation', CONSTRAINT = 'user_tenant_primary_only';
  END IF;
  RETURN NEW;
END;
$$
""",
    """
CREATE TRIGGER user_tenant_check_primary
  BEFORE INSERT OR UPDATE OF user_uid, tenant_uid ON onboard.user_tenant
  FOR EACH ROW EXECUTE FUNCTION onboard.user_tenant_check_primary()
""",
    f"""
CREATE FUNCTION onboard.user_addon_info_protect_primary() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF (
    SELECT count(*) FROM onboard.user_tenant
    WHERE user_uid = OLD.user_uid AND tenant_uid <> '{_UNASSIGNED}'
  ) > 1 THEN
    RAISE EXCEPTION 'A user with several tenants must stay primary'
      USING ERRCODE = 'check_violation', CONSTRAINT = 'user_tenant_primary_only';
  END IF;
  RETURN NEW;
END;
$$
""",
    """
CREATE TRIGGER user_addon_info_protect_primary
  BEFORE UPDATE OF is_primary ON onboard.user_addon_info
  FOR EACH ROW WHEN (OLD.is_primary AND NOT NEW.is_primary)
  EXECUTE FUNCTION onboard.user_addon_info_protect_primary()
""",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
