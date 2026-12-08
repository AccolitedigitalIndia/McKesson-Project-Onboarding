# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

Internal tenants: more than one, with reserved uids that follow one pattern, and a rule for who may
hold several tenants

* The reserved tenant uids follow one pattern, so branches never pick the same one: McKesson
  ``...010000``, Provider Solutions (PS) ``...020000``, SES ``...030000`` (the last group reads
  10000, 20000, 30000). McKesson was ``...000001`` (migration 0003). This migration moves it: the
  new tenant row is created, every membership (``user_tenant``) and role (``user_group``) that
  pointed at the old uid is pointed at the new one in place (so their audit columns are kept), and
  the old row is deleted. Anything else that still points at the old uid makes the delete fail and
  the whole migration roll back; nothing is half-moved.
* ``tenant_reserved_uid_ck`` used to say "the reserved uid is the internal tenant, and nothing else
  can be internal", which refused any second internal tenant. It now says only that the reserved
  uids are internal. ``tenant_internal_active_ck`` covers all three, and ``tenant_protect_internal``
  refuses to delete or renumber any of them.
* Two internal tenants are seeded: ``PS`` (Provider Solutions, which owns the cases of phase 1) and
  ``SES`` (reserved for later, no members).
* Every internal user who belongs to the McKesson tenant also becomes a member of Provider
  Solutions, with the roles (``user_group``) they hold in the McKesson tenant. Nothing is removed
  from the McKesson tenant (it stays the super tenant), so the data of a database that already
  has staff in it is kept.
* Only a primary external user can belong to several tenants. A trigger on ``user_tenant`` refuses
  a second tenant for a non-primary external user (the ``UNASSIGNED`` placeholder does not count),
  and a trigger on ``user_addon_info`` refuses to clear ``is_primary`` while the user has several
  tenants. Existing rows are not checked: the rule applies to new rows. Known limits: two
  concurrent inserts for one user can both pass (only an administrator adds memberships, one at a
  time), and changing ``user_type`` after memberships exist is not re-checked.

The downgrade deletes the Provider Solutions and SES memberships, roles and tenants and moves
McKesson back to ``...000001``. It also refuses while an internal tenant other than the three reserved ones exists (before 0011
the database allowed only one). It refuses to run while a user belongs to Provider Solutions or SES
without belonging to the McKesson tenant, or holds a role there that they do not hold in the
McKesson tenant: deleting those rows would lose access that nothing else records. Anything else that
points at the tenants (a later table with a foreign key) makes the delete fail, on purpose.

The revision id has the MTIS prefix so it never collides with a revision of another branch. If
another branch is merged first, point ``down_revision`` at that branch's head (a one-line change).

Revision ID: MTIS_0001
Revises: 0011
"""

from alembic import op

revision = "MTIS_0001"
down_revision = "0011"
branch_labels = None
depends_on = None

# Frozen copies of the reserved tenant uids (migrations never import application code).
_OLD_ROOT = "00000000-0000-0000-0000-000000000001"  # McKesson before this migration (0003)
_ROOT = "00000000-0000-0000-0000-000000010000"  # McKesson, the super tenant
_PS = "00000000-0000-0000-0000-000000020000"
_SES = "00000000-0000-0000-0000-000000030000"
_UNASSIGNED = "00000000-0000-0000-0000-000000000002"
_RESERVED = f"'{_ROOT}', '{_PS}', '{_SES}'"

_MEMBERSHIP_FK_DROP = "ALTER TABLE onboard.user_group DROP CONSTRAINT user_group_membership_fk"
_MEMBERSHIP_FK_ADD = (
    "ALTER TABLE onboard.user_group ADD CONSTRAINT user_group_membership_fk "
    "FOREIGN KEY (user_uid, tenant_uid) REFERENCES onboard.user_tenant (user_uid, tenant_uid) "
    "ON DELETE CASCADE"
)


def _repoint(old: str, new: str) -> list[str]:
    """Point every membership and role of tenant ``old`` at tenant ``new``, in place. A role row
    needs its membership row (user_group_membership_fk, which has no ON UPDATE CASCADE), so the
    key is dropped while both tables are updated and put back after."""
    return [
        _MEMBERSHIP_FK_DROP,
        f"UPDATE onboard.user_tenant SET tenant_uid = '{new}' WHERE tenant_uid = '{old}'",
        f"UPDATE onboard.user_group SET tenant_uid = '{new}' WHERE tenant_uid = '{old}'",
        _MEMBERSHIP_FK_ADD,
    ]


_UPGRADE = [
    # 1. Allow more than one internal tenant. The old check refused every internal tenant but the
    #    root, so it has to change before the new tenants can be inserted.
    "ALTER TABLE onboard.tenant DROP CONSTRAINT tenant_reserved_uid_ck",
    f"ALTER TABLE onboard.tenant ADD CONSTRAINT tenant_reserved_uid_ck CHECK (uid NOT IN ({_RESERVED}) OR tenant_type = 'internal')",
    "ALTER TABLE onboard.tenant DROP CONSTRAINT tenant_internal_active_ck",
    f"ALTER TABLE onboard.tenant ADD CONSTRAINT tenant_internal_active_ck CHECK (uid NOT IN ({_RESERVED}) OR status = 'active')",
    # The protection now covers the three new uids. The old McKesson uid is no longer protected,
    # so step 4 can delete it.
    f"""
CREATE OR REPLACE FUNCTION onboard.tenant_protect_internal() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.uid IN ({_RESERVED}) THEN
    RAISE EXCEPTION 'A reserved internal tenant cannot be deleted or renumbered';
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$
""",
    # 2. The three reserved tenants. The old McKesson row gives up its code (it is unique) until
    #    it is deleted. A conflict on the uid means the row exists; a clash on the code with
    #    another uid is an error on purpose.
    f"UPDATE onboard.tenant SET tenant_code = 'MCKESSON_OLD' WHERE uid = '{_OLD_ROOT}'",
    "INSERT INTO onboard.tenant (uid, tenant_code, tenant_type, name) VALUES "
    f"('{_ROOT}', 'MCKESSON', 'internal', 'McKesson'), "
    f"('{_PS}', 'PS', 'internal', 'Provider Solutions'), "
    f"('{_SES}', 'SES', 'internal', 'SES') "
    "ON CONFLICT (uid) DO NOTHING",
    # 3. Move McKesson's members and roles to the new uid.
    *_repoint(_OLD_ROOT, _ROOT),
    # 4. The old row goes. A foreign key from anywhere else makes this fail and rolls back all of
    #    the migration.
    f"DELETE FROM onboard.tenant WHERE uid = '{_OLD_ROOT}'",
    # 5. Staff in the McKesson tenant also join Provider Solutions, with the same roles. The
    #    memberships first: a role row needs its membership row (user_group_membership_fk).
    f"""
INSERT INTO onboard.user_tenant (user_uid, tenant_uid)
SELECT ut.user_uid, '{_PS}'
FROM onboard.user_tenant ut
JOIN onboard."user" u ON u.uid = ut.user_uid
WHERE ut.tenant_uid = '{_ROOT}' AND u.user_type = 'internal'
ON CONFLICT (user_uid, tenant_uid) DO NOTHING
""",
    f"""
INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid)
SELECT user_uid, group_uid, '{_PS}'
FROM onboard.user_group
WHERE tenant_uid = '{_ROOT}'
ON CONFLICT ON CONSTRAINT user_group_triple_uk DO NOTHING
""",
    # 6. Only a primary external user can belong to several tenants. A user with no
    #    user_addon_info row counts as not primary. UNASSIGNED (where invited users wait) is not
    #    counted. FOR SHARE keeps the user's primary flag from changing under the check.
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

_DOWNGRADE = [
    # The new triggers first, then the tenants. Stop if anything beyond the copies made by this
    # migration still uses a tenant: deleting it would delete real work.
    "DROP TRIGGER user_addon_info_protect_primary ON onboard.user_addon_info",
    "DROP FUNCTION onboard.user_addon_info_protect_primary()",
    "DROP TRIGGER user_tenant_check_primary ON onboard.user_tenant",
    "DROP FUNCTION onboard.user_tenant_check_primary()",
    f"""
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM onboard.user_tenant ut
    WHERE ut.tenant_uid IN ('{_PS}', '{_SES}')
      AND NOT EXISTS (
        SELECT 1 FROM onboard.user_tenant r WHERE r.user_uid = ut.user_uid AND r.tenant_uid = '{_ROOT}'
      )
  ) THEN
    RAISE EXCEPTION
      'Cannot downgrade MTIS_0001: some users belong to Provider Solutions or SES but not to the McKesson tenant. '
      'Add them to the McKesson tenant (with their roles) or remove them first.';
  END IF;
  IF EXISTS (
    SELECT 1 FROM onboard.user_group g
    WHERE g.tenant_uid IN ('{_PS}', '{_SES}')
      AND NOT EXISTS (
        SELECT 1 FROM onboard.user_group r
        WHERE r.user_uid = g.user_uid AND r.group_uid = g.group_uid AND r.tenant_uid = '{_ROOT}'
      )
  ) THEN
    RAISE EXCEPTION
      'Cannot downgrade MTIS_0001: some roles are held in Provider Solutions or SES only. '
      'Give them in the McKesson tenant first, or remove them.';
  END IF;
  IF EXISTS (
    SELECT 1 FROM onboard.tenant
    WHERE tenant_type = 'internal' AND uid NOT IN ('{_ROOT}', '{_PS}', '{_SES}')
  ) THEN
    RAISE EXCEPTION
      'Cannot downgrade MTIS_0001: an internal tenant other than McKesson, Provider Solutions and SES exists. '
      'Before 0011 the database allowed only one internal tenant; delete or convert the extra tenant first.';
  END IF;
END
$$
""",
    f"DELETE FROM onboard.user_group WHERE tenant_uid IN ('{_PS}', '{_SES}')",
    f"DELETE FROM onboard.user_tenant WHERE tenant_uid IN ('{_PS}', '{_SES}')",
    # The tenants are protected from deletion by the trigger, so lift it while they are removed.
    "ALTER TABLE onboard.tenant DISABLE TRIGGER tenant_protect_internal",
    f"DELETE FROM onboard.tenant WHERE uid IN ('{_PS}', '{_SES}')",
    # McKesson goes back to its old uid: the old row first (under the code the new one gives up),
    # then the members and roles, then the new row.
    f"UPDATE onboard.tenant SET tenant_code = 'MCKESSON_NEW' WHERE uid = '{_ROOT}'",
    f"INSERT INTO onboard.tenant (uid, tenant_code, tenant_type, name) VALUES ('{_OLD_ROOT}', 'MCKESSON', 'internal', 'McKesson') ON CONFLICT (uid) DO NOTHING",
    *_repoint(_ROOT, _OLD_ROOT),
    f"DELETE FROM onboard.tenant WHERE uid = '{_ROOT}'",
    "ALTER TABLE onboard.tenant ENABLE TRIGGER tenant_protect_internal",
    # Back to the single internal tenant.
    "ALTER TABLE onboard.tenant DROP CONSTRAINT tenant_internal_active_ck",
    f"ALTER TABLE onboard.tenant ADD CONSTRAINT tenant_internal_active_ck CHECK (uid <> '{_OLD_ROOT}' OR status = 'active')",
    "ALTER TABLE onboard.tenant DROP CONSTRAINT tenant_reserved_uid_ck",
    f"ALTER TABLE onboard.tenant ADD CONSTRAINT tenant_reserved_uid_ck CHECK ((uid = '{_OLD_ROOT}') = (tenant_type = 'internal'))",
    f"""
CREATE OR REPLACE FUNCTION onboard.tenant_protect_internal() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.uid = '{_OLD_ROOT}' THEN
    RAISE EXCEPTION 'The internal tenant cannot be deleted or renumbered';
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$
""",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
