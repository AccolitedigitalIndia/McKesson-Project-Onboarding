# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

``runtime.sync_run``: one row per run of a data sync, so the dashboard can say when the last one worked (MPL-943).

The Command Center dashboard shows a banner when the Salesforce sync is out of date ("last sync: 3
hours ago"). Nothing in the database held that, so this table records each run of a sync:

* ``source``: which sync ran (``salesforce`` today). A text, not a list, so another sync can use the
  table without a migration.
* ``status``: ``running``, ``succeeded`` or ``failed``.
* ``started_at`` / ``finished_at``: when it began and when it ended. ``finished_at`` is empty exactly
  while the run is ``running``.
* ``error``: why a failed run failed (a short message, never a record or personal data).

"When did the sync last work" is the newest ``finished_at`` of a ``succeeded`` row of that source; an
index on exactly that makes it a single-row read.

The table has no ``tenant_uid``: a sync is the platform's own work, not a customer's data, which is
why this is not one of the tenant-scoped ``runtime`` tables. It carries the standard columns, the
``updated_at`` trigger and the retention check like every other table. A run is created and ended by
the service doing the sync (as its own user, normally the system user); nothing writes to the table
yet.

Safe to repeat (``IF NOT EXISTS``, the trigger dropped and created again): the release retry Job runs
this revision a second time on a database that already has the table. The downgrade drops the table
and the run history in it.

Revision ID: CCD_0004
Revises: CCD_0003
"""

from alembic import op

revision = "CCD_0004"
down_revision = "CCD_0003"
branch_labels = None
depends_on = None

_UPGRADE = (
    r"""
CREATE TABLE IF NOT EXISTS runtime.sync_run (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  source                         text NOT NULL,
  status                         text NOT NULL DEFAULT 'running',
  started_at                     timestamptz NOT NULL DEFAULT now(),
  finished_at                    timestamptz,
  error                          text,
  CONSTRAINT sync_run_pk PRIMARY KEY (uid),
  CONSTRAINT sync_run_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT sync_run_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT sync_run_source_ck CHECK (btrim(source) <> ''),
  CONSTRAINT sync_run_status_ck CHECK (status IN ('running', 'succeeded', 'failed')),
  CONSTRAINT sync_run_finished_ck CHECK ((status = 'running') = (finished_at IS NULL)),
  CONSTRAINT sync_run_error_ck CHECK (error IS NULL OR status = 'failed'),
  CONSTRAINT sync_run_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    # "When did this sync last work": the newest finished successful run of a source.
    "CREATE INDEX IF NOT EXISTS sync_run_last_success ON runtime.sync_run (source, finished_at DESC) "
    "WHERE status = 'succeeded'",
    "DROP TRIGGER IF EXISTS sync_run_set_updated_at ON runtime.sync_run",
    "CREATE TRIGGER sync_run_set_updated_at BEFORE UPDATE ON runtime.sync_run "
    "FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()",
)


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS runtime.sync_run")
