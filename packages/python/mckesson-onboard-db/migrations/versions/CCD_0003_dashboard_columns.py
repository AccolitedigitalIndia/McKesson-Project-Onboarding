# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

Five columns the Command Center dashboard and its case panel show but the database did not hold (MPL-943).

They come from the UI-to-database mapping of the Onboarding Specialist dashboard against the workflow
engine's tables. Every column is new and optional or has a default, so no existing row, query or insert
changes. The types are PROPOSED: whoever wires the dashboard to the database may adjust them.

* ``runtime.onboarding_case.case_number`` (text, unique): the readable number people search by
  (``CASE-000042``). ``opportunity_id`` is the Salesforce id, not something a person types. It is
  filled from a sequence, so existing cases get a number now and new cases get one without the
  insert naming it.
* ``runtime.onboarding_case.priority_score`` (integer, default 0): the score behind "High" and
  "Standard" priority. The dashboard compares it with a threshold that belongs in ``config_parameter``
  (no row is added here: the threshold is a product decision).
* ``runtime.exception_instance.due_at`` (timestamptz, optional): when a blocker should be resolved by,
  so a late blocker can be flagged. ``raised_at`` already says when it started.
* ``runtime.outbox_action.read_at`` (timestamptz, optional): when the recipient opened a notice.
  Empty means unread, which is what the notification bell counts. It is a state of the notice, not a
  delivery state, so ``status`` and ``sent_at`` are unchanged.
* ``config.notification_template.action_label`` (text, optional): the text of the button inside a
  notice (for example "Reconcile answers"). ``subject`` and ``body`` already hold the rest.

Nothing reads or writes these columns yet: the dashboard still serves mock cases. This revision only
makes room for them.

Every step is safe to repeat: the release retry Job stamps the database back to the revision before
WFR_0001 and upgrades again, which runs this revision a second time on a database that already has the
columns. The constraints are dropped and added again, never added twice.

Downgrade removes the columns, the constraints and the sequence; the values in them are lost.

The ``CCD_`` prefix (Command Center Dashboard) keeps the revision id from clashing with another
team's migration, like CCD_0002.

Revision ID: CCD_0003
Revises: PWLOGIN_0003
"""

from alembic import op

revision = "CCD_0003"
down_revision = "PWLOGIN_0003"
branch_labels = None
depends_on = None

_UPGRADE = (
    # The case number: a sequence gives every existing and every new case a number.
    "CREATE SEQUENCE IF NOT EXISTS runtime.onboarding_case_number_seq",
    "ALTER TABLE runtime.onboarding_case ADD COLUMN IF NOT EXISTS case_number text NOT NULL "
    "DEFAULT 'CASE-' || lpad(nextval('runtime.onboarding_case_number_seq')::text, 6, '0')",
    "ALTER TABLE runtime.onboarding_case DROP CONSTRAINT IF EXISTS onboarding_case_case_number_uk",
    "ALTER TABLE runtime.onboarding_case ADD CONSTRAINT onboarding_case_case_number_uk UNIQUE (case_number)",
    # The priority score.
    "ALTER TABLE runtime.onboarding_case ADD COLUMN IF NOT EXISTS priority_score integer NOT NULL DEFAULT 0",
    "ALTER TABLE runtime.onboarding_case DROP CONSTRAINT IF EXISTS onboarding_case_priority_score_ck",
    "ALTER TABLE runtime.onboarding_case ADD CONSTRAINT onboarding_case_priority_score_ck CHECK (priority_score >= 0)",
    # A blocker's due time, a notice's read time, a notice button's label.
    "ALTER TABLE runtime.exception_instance ADD COLUMN IF NOT EXISTS due_at timestamptz",
    "ALTER TABLE runtime.outbox_action ADD COLUMN IF NOT EXISTS read_at timestamptz",
    "ALTER TABLE config.notification_template ADD COLUMN IF NOT EXISTS action_label text",
)

_DOWNGRADE = (
    "ALTER TABLE config.notification_template DROP COLUMN IF EXISTS action_label",
    "ALTER TABLE runtime.outbox_action DROP COLUMN IF EXISTS read_at",
    "ALTER TABLE runtime.exception_instance DROP COLUMN IF EXISTS due_at",
    "ALTER TABLE runtime.onboarding_case DROP CONSTRAINT IF EXISTS onboarding_case_priority_score_ck",
    "ALTER TABLE runtime.onboarding_case DROP COLUMN IF EXISTS priority_score",
    "ALTER TABLE runtime.onboarding_case DROP CONSTRAINT IF EXISTS onboarding_case_case_number_uk",
    "ALTER TABLE runtime.onboarding_case DROP COLUMN IF EXISTS case_number",
    "DROP SEQUENCE IF EXISTS runtime.onboarding_case_number_seq",
)


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
