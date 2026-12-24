# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user_session: signed-in sessions

One row per session, for a user of any type. The browser holds a random secret and only its
SHA-256 is stored (``token_hash``), so a leaked table does not hand out live sessions. Ending a
session deletes the row. Permissions and tenants are not stored here: they are read from
``user_group`` (staff roles assigned in the portal) / the user's role and ``user_tenant`` on every
call.

``idp_refresh_token_enc`` holds the Okta refresh token, already encrypted by the application.

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

_UPGRADE = [
    """
CREATE TABLE onboard.user_session (
  uid                   uuid NOT NULL DEFAULT gen_random_uuid(),
  user_uid              uuid NOT NULL,
  token_hash            bytea NOT NULL,
  idp_issuer            text NOT NULL,
  idp_session_id        text,
  expires_at            timestamptz NOT NULL,
  last_seen_at          timestamptz NOT NULL DEFAULT now(),
  role_refreshed_at     timestamptz NOT NULL DEFAULT now(),
  idp_refresh_token_enc bytea,
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  created_by            uuid,
  updated_by            uuid,
  retention_days        integer,
  CONSTRAINT user_session_pk                PRIMARY KEY (uid),
  CONSTRAINT user_session_token_hash_uk     UNIQUE (token_hash),
  CONSTRAINT user_session_expiry_ck         CHECK (expires_at > created_at),
  CONSTRAINT user_session_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  -- deleting a user ends their sessions
  CONSTRAINT user_session_user_uid_fk       FOREIGN KEY (user_uid)
    REFERENCES onboard."user" (uid) ON DELETE CASCADE,
  CONSTRAINT user_session_created_by_fk     FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT user_session_updated_by_fk     FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid)
)
""",
    "CREATE INDEX user_session_user_uid_idx ON onboard.user_session (user_uid)",
    "CREATE INDEX user_session_expires_at_idx ON onboard.user_session (expires_at)",
    "CREATE TRIGGER user_session_set_updated_at BEFORE UPDATE ON onboard.user_session "
    "FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE onboard.user_session")  # takes its indexes and trigger with it
