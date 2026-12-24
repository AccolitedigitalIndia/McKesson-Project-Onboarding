# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

An onboarding case carries the INTERNAL tenant that owns it (ADR-0008, stage 2).

A case already has ``tenant_uid``, the customer (an external tenant). This adds
``owning_tenant_uid``, the internal tenant that works the case: phase 1 has one, Provider
Solutions (``PS``). Visibility then follows from the two columns:

* an external user sees the cases whose ``tenant_uid`` is one of their tenants;
* an internal user sees the cases whose ``owning_tenant_uid`` is one of their tenants;
* a member of the super tenant (McKesson) sees every case.

Tasks and the rest of ``runtime`` reach their case through the existing ``*_case_tenant_fk``
keys, so they need no column of their own.

What the database enforces:

* NOT NULL, and a foreign key to ``onboard.tenant``. There is no default: whoever creates a case
  names its owner, so a forgotten owner is an error and not a quiet assignment to Provider
  Solutions (the intake sets it, with a TODO, in ``services/mckesson-onboard-workflow-runner``).
* the owner is an INTERNAL tenant. A CHECK cannot read another table, so a trigger does it, on
  insert and when the column changes (the same way ``user_tenant_check_type`` guards a membership).
  Tenants never change type, and the three reserved internal tenants cannot be deleted.
* an index on the column, because every internal user's list filters on it (the customer
  column already has one, ``onboarding_case_tenant``).

Cases that already exist (dev may have some) become Provider Solutions cases: the owner of every
case in phase 1.

The downgrade drops the trigger, the index and the column. Which tenant owned a case is lost.

Revision ID: WFE_0002
Revises: WFE_0001
"""

from alembic import op

revision = "WFE_0002"
down_revision = "WFE_0001"
branch_labels = None
depends_on = None

# Provider Solutions, seeded by MTIS_0001. The migration keeps its own copy of the literal: it
# must not import application code.
_PS = "00000000-0000-0000-0000-000000020000"

_UPGRADE = [
    "ALTER TABLE runtime.onboarding_case ADD COLUMN owning_tenant_uid uuid",
    f"UPDATE runtime.onboarding_case SET owning_tenant_uid = '{_PS}'",
    "ALTER TABLE runtime.onboarding_case ALTER COLUMN owning_tenant_uid SET NOT NULL",
    "ALTER TABLE runtime.onboarding_case ADD CONSTRAINT onboarding_case_owning_tenant_uid_fk "
    "FOREIGN KEY (owning_tenant_uid) REFERENCES onboard.tenant (uid)",
    "CREATE INDEX onboarding_case_owning_tenant_uid_idx ON runtime.onboarding_case (owning_tenant_uid)",
    """
CREATE FUNCTION runtime.onboarding_case_check_owning_tenant() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  owner_type text;
BEGIN
  IF NEW.owning_tenant_uid IS NULL THEN
    RETURN NEW;  -- NOT NULL reports it
  END IF;
  SELECT tenant_type INTO owner_type FROM onboard.tenant WHERE uid = NEW.owning_tenant_uid;
  IF owner_type IS DISTINCT FROM 'internal' THEN
    RAISE EXCEPTION 'An onboarding case must be owned by an internal tenant (owning_tenant_uid)'
      USING ERRCODE = 'check_violation', CONSTRAINT = 'onboarding_case_owning_tenant_internal_ck';
  END IF;
  RETURN NEW;
END
$$
""",
    """
CREATE TRIGGER onboarding_case_check_owning_tenant
  BEFORE INSERT OR UPDATE OF owning_tenant_uid ON runtime.onboarding_case
  FOR EACH ROW EXECUTE FUNCTION runtime.onboarding_case_check_owning_tenant()
""",
]

_DOWNGRADE = [
    "DROP TRIGGER onboarding_case_check_owning_tenant ON runtime.onboarding_case",
    "DROP FUNCTION runtime.onboarding_case_check_owning_tenant()",
    "DROP INDEX runtime.onboarding_case_owning_tenant_uid_idx",
    "ALTER TABLE runtime.onboarding_case DROP CONSTRAINT onboarding_case_owning_tenant_uid_fk",
    "ALTER TABLE runtime.onboarding_case DROP COLUMN owning_tenant_uid",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
