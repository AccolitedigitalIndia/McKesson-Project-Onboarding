# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

Scheduled jobs (MPL-1172): onboard.job_run and onboard.inactive_user_report_item.

``job_run`` records each run of a scheduled job: when it started and ended, whether it succeeded,
and, for a failure, only the exception class (a message can carry personal data; the trace is in
the logs). ``inactive_user_report_item`` holds the rows of the first job's report: the users who had
not signed in for the configured number of days when that run started. Both follow the standard
columns of the onboard schema. Deleting a user or a run deletes its report rows.

Every statement is safe to run again: the workflow-release retry stamps the revision back and upgrades
to head, which runs this migration a second time on a database that already has the tables.

Revision ID: JOBS_0001
Revises: SALES_0001, AUDIT_0001 (it also joins these two heads of dev into one)
"""

from alembic import op

revision = "JOBS_0001"
down_revision = ("SALES_0001", "AUDIT_0001")
branch_labels = None
depends_on = None

_UPGRADE = [
    """
CREATE TABLE IF NOT EXISTS onboard.job_run (
  uid            uuid NOT NULL DEFAULT gen_random_uuid(),
  job_name       text NOT NULL,
  status         text NOT NULL DEFAULT 'running',
  started_at     timestamptz NOT NULL DEFAULT now(),
  finished_at    timestamptz,
  error_type     text,
  result         jsonb,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  created_by     uuid,
  updated_by     uuid,
  retention_days integer,
  CONSTRAINT job_run_pk                PRIMARY KEY (uid),
  CONSTRAINT job_run_status_ck         CHECK (status IN ('running', 'succeeded', 'failed')),
  CONSTRAINT job_run_finished_ck       CHECK ((status = 'running') = (finished_at IS NULL)),
  CONSTRAINT job_run_error_ck          CHECK (error_type IS NULL OR status = 'failed'),
  CONSTRAINT job_run_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT job_run_created_by_fk     FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT job_run_updated_by_fk     FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid)
)
""",
    "CREATE INDEX IF NOT EXISTS job_run_job_name_started_at_idx ON onboard.job_run (job_name, started_at DESC)",
    "DROP TRIGGER IF EXISTS job_run_set_updated_at ON onboard.job_run",
    "CREATE TRIGGER job_run_set_updated_at BEFORE UPDATE ON onboard.job_run "
    "FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()",
    """
CREATE TABLE IF NOT EXISTS onboard.inactive_user_report_item (
  uid            uuid NOT NULL DEFAULT gen_random_uuid(),
  job_run_uid    uuid NOT NULL,
  user_uid       uuid NOT NULL,
  user_status    text NOT NULL,
  inactive_since timestamptz NOT NULL,
  days_inactive  integer NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  created_by     uuid,
  updated_by     uuid,
  retention_days integer,
  CONSTRAINT inactive_user_report_item_pk                PRIMARY KEY (uid),
  CONSTRAINT inactive_user_report_item_run_user_uk       UNIQUE (job_run_uid, user_uid),
  CONSTRAINT inactive_user_report_item_days_ck           CHECK (days_inactive >= 0),
  CONSTRAINT inactive_user_report_item_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  -- deleting a run or a user deletes the rows that name them
  CONSTRAINT inactive_user_report_item_job_run_uid_fk    FOREIGN KEY (job_run_uid)
    REFERENCES onboard.job_run (uid) ON DELETE CASCADE,
  CONSTRAINT inactive_user_report_item_user_uid_fk       FOREIGN KEY (user_uid)
    REFERENCES onboard."user" (uid) ON DELETE CASCADE,
  CONSTRAINT inactive_user_report_item_created_by_fk     FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT inactive_user_report_item_updated_by_fk     FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid)
)
""",
    "CREATE INDEX IF NOT EXISTS inactive_user_report_item_user_uid_idx ON onboard.inactive_user_report_item (user_uid)",
    "DROP TRIGGER IF EXISTS inactive_user_report_item_set_updated_at ON onboard.inactive_user_report_item",
    "CREATE TRIGGER inactive_user_report_item_set_updated_at BEFORE UPDATE ON onboard.inactive_user_report_item "
    "FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS onboard.inactive_user_report_item")  # takes its indexes and trigger too
    op.execute("DROP TABLE IF EXISTS onboard.job_run")
