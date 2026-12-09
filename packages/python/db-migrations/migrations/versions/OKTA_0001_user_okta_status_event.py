# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user_okta_status_event: the Okta lifecycle events applied to a user (MPL344-D1)

bff-customer's Okta event hook receives ``user.lifecycle.activate`` / ``suspend`` / ``unsuspend`` /
``deactivate`` / ``delete.initiated`` and the user-service applies each to the external user with
that Okta id. One row per event: Okta's event uuid (unique, so a redelivery is not applied twice),
Okta's ``published`` time (the user's state follows the newest event by that time; an older one is
kept as ``superseded``), and the OnBoard status before and after, which makes the table the history
of Okta-driven transitions. ``factors_reset_at`` is set once the reactivation's factor reset
has been done, so a late redelivery does not wipe a passkey the person has since set up. No personal data: ids, types, statuses and times only.

Revision ID: OKTA_0001
Revises: MTIS_0001
"""

from alembic import op

revision = "OKTA_0001"
down_revision = "MTIS_0001"
branch_labels = None
depends_on = None

_UPGRADE = [
    """
CREATE TABLE onboard.user_okta_status_event (
  uid             uuid NOT NULL DEFAULT gen_random_uuid(),
  user_uid        uuid NOT NULL,
  okta_event_id   text NOT NULL,
  event_type      text NOT NULL,
  okta_user_id    text NOT NULL,
  occurred_at     timestamptz NOT NULL,
  okta_status     text,
  status_before   text NOT NULL,
  status_after    text NOT NULL,
  outcome         text NOT NULL,
  factors_reset_at timestamptz,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  created_by      uuid,
  updated_by      uuid,
  retention_days  integer,
  CONSTRAINT user_okta_status_event_pk                PRIMARY KEY (uid),
  CONSTRAINT user_okta_status_event_okta_event_id_uk  UNIQUE (okta_event_id),
  CONSTRAINT user_okta_status_event_status_before_ck  CHECK (status_before IN ('invited', 'active', 'disabled')),
  CONSTRAINT user_okta_status_event_status_after_ck   CHECK (status_after IN ('invited', 'active', 'disabled')),
  CONSTRAINT user_okta_status_event_outcome_ck        CHECK (outcome IN ('applied', 'unchanged', 'superseded')),
  CONSTRAINT user_okta_status_event_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  -- deleting a user deletes their history
  CONSTRAINT user_okta_status_event_user_uid_fk       FOREIGN KEY (user_uid)
    REFERENCES onboard."user" (uid) ON DELETE CASCADE,
  CONSTRAINT user_okta_status_event_created_by_fk     FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT user_okta_status_event_updated_by_fk     FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid)
)
""",
    "CREATE INDEX user_okta_status_event_user_uid_occurred_at_idx "
    "ON onboard.user_okta_status_event (user_uid, occurred_at)",
    "CREATE INDEX user_okta_status_event_okta_user_id_idx "
    "ON onboard.user_okta_status_event (okta_user_id)",
    "CREATE TRIGGER user_okta_status_event_set_updated_at BEFORE UPDATE "
    "ON onboard.user_okta_status_event FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE onboard.user_okta_status_event")  # takes its indexes and trigger
