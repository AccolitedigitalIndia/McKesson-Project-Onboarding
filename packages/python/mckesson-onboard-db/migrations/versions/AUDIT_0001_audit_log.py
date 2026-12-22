# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

The audit store (MPL-1184): ``audit.audit_log``

One row per recorded change: what changed (``old_values`` / ``new_values`` / ``changed_fields``),
who changed it (``actor_uid`` for a person, ``actor_service`` for the calling service), and when
(``occurred_at``). A create has no old value, a delete has no new one.

* The table can only be added to. A trigger refuses every UPDATE and DELETE, and a statement
  trigger refuses TRUNCATE, for every writer, the API and plain SQL alike. Rows leave it only
  through a retention job that disables the triggers on purpose (not built here).
* A row with no time, no actor (person or service) or no action is refused (``NOT NULL`` and
  ``audit_log_actor_ck``). An ``override`` needs a reason and a person (``audit_log_override_ck``).
* The triggers do not stop the table owner or a superuser (``ALTER TABLE ... DISABLE TRIGGER``,
  ``DROP TABLE``): the application must connect as a role that does not own the table. No
  per-service roles exist in this repository yet, so that is a deployment step, not something this
  revision can enforce. ``tenant_uid`` is set when the route knows one tenant (a task, a role
  assignment); a row with none is read only by the super tenant.

* The table lives in its own schema, so it is not one of the ``onboard`` tables the models and
  ``alembic check`` describe.

Every statement can run again: the workflow-release retry job replays later migrations.

Revision ID: AUDIT_0001
Revises: SOFTDEL_0001
"""

from alembic import op

revision = "AUDIT_0001"
down_revision = "SOFTDEL_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS audit")
    op.execute(
        r"""
CREATE TABLE IF NOT EXISTS audit.audit_log (
  uid            uuid        NOT NULL DEFAULT gen_random_uuid(),
  occurred_at    timestamptz NOT NULL DEFAULT now(),
  action         text        NOT NULL,
  entity_type    text        NOT NULL,
  entity_uid     text,
  case_ref       text,
  tenant_uid     uuid,
  actor_uid      uuid,
  actor_service  text,
  idp_user_id    text,
  session_uid    uuid,
  old_values     jsonb,
  new_values     jsonb,
  changed_fields text[]      NOT NULL DEFAULT '{}',
  rule_version   text,
  reason         text,
  request_id     text,
  route          text,
  CONSTRAINT audit_log_pk PRIMARY KEY (uid),
  CONSTRAINT audit_log_action_ck CHECK (action IN ('create', 'update', 'delete', 'status_change', 'override', 'approve', 'publish')),
  CONSTRAINT audit_log_actor_ck CHECK (actor_uid IS NOT NULL OR actor_service IS NOT NULL),
  CONSTRAINT audit_log_entity_type_ck CHECK (length(btrim(entity_type)) > 0),
  CONSTRAINT audit_log_override_ck CHECK (action <> 'override' OR (actor_uid IS NOT NULL AND length(btrim(coalesce(reason, ''))) > 0))
)"""
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS audit_log_case_ref_idx ON audit.audit_log (case_ref, occurred_at, uid) WHERE case_ref IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS audit_log_entity_idx ON audit.audit_log (entity_type, entity_uid, occurred_at, uid)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS audit_log_tenant_idx ON audit.audit_log (tenant_uid, case_ref, occurred_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS audit_log_actor_uid_idx ON audit.audit_log (actor_uid, occurred_at) WHERE actor_uid IS NOT NULL"
    )
    op.execute(
        r"""
CREATE OR REPLACE FUNCTION audit.reject_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: add a row instead of changing or deleting one', TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
END $$"""
    )
    op.execute("DROP TRIGGER IF EXISTS audit_log_no_update_delete ON audit.audit_log")
    op.execute(
        "CREATE TRIGGER audit_log_no_update_delete BEFORE UPDATE OR DELETE ON audit.audit_log FOR EACH ROW EXECUTE FUNCTION audit.reject_change()"
    )
    op.execute("DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit.audit_log")
    op.execute(
        "CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit.audit_log FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_change()"
    )


def downgrade() -> None:
    # Dropping the table removes its triggers AND every audit row: never downgrade past this in an
    # environment whose history matters (ADR-0012).
    op.execute("DROP TABLE IF EXISTS audit.audit_log")
    op.execute("DROP FUNCTION IF EXISTS audit.reject_change()")
    op.execute("DROP SCHEMA IF EXISTS audit")
