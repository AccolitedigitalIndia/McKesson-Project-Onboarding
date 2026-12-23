# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

MPL-1081 / MPL-1082: the onboarding settings are held as data, not code, so the case start checks can change without a
release.

``config.onboarding_settings`` holds ONE document per version (``settings``, a JSON object): the required
opportunity fields, the lookup timeout / retry / on-off per source, the release check and the
notification template mappings. Settings are **versioned**: a save never changes a settings
document, it adds the next ``version_no``. Exactly one row is ``current`` (a partial unique index;
``is_current`` always equals ``status = 'current'``), earlier ones are ``superseded``. A save made
after the freeze date (``config.config_parameter`` ``onboarding_settings_freeze_from``) is stored as
``held`` and changes nothing until a DIFFERENT person releases it (``decided_by`` cannot be the
author of a current version) or rejects it (``rejected``).

Version 1 is seeded with the defaults the runner had in code, so nothing changes until an
administrator saves. The freeze date is seeded as a foundation parameter (2027-02-03).

Every change is also written to ``config.config_change_log`` by the application (who, what, when).
No personal data lives here.

Safe to repeat: the release retry Job stamps the database back and upgrades again, which runs this
revision a second time on a database that already has the table. The seeds are inserted only when
missing.

Revision ID: OSET_0001
Revises: ASSIGN_0001
"""

from alembic import op

revision = "OSET_0001"
down_revision = "ASSIGN_0001"
branch_labels = None
depends_on = None

# The system user (the application's SYSTEM_USER_UID constant), written out: a migration is a frozen
# snapshot and imports nothing from the application.
_SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"

# Version 1: the defaults of the application at the time of this revision (frozen copy).
_DEFAULTS = (
    '{"required_fields": ["legal_name", "address", "primary_contact_email", "specialty", "location_count"], '
    '"lookups": {'
    '"lexisnexis": {"enabled": true, "timeout_seconds": 60.0, "max_attempts": 2, "backoff_seconds": 0}, '
    '"hibcc": {"enabled": true, "timeout_seconds": 60.0, "max_attempts": 2, "backoff_seconds": 0}, '
    '"npi": {"enabled": true, "timeout_seconds": 60.0, "max_attempts": 2, "backoff_seconds": 0}, '
    '"dnb": {"enabled": false, "timeout_seconds": 60.0, "max_attempts": 2, "backoff_seconds": 0}}, '
    '"release_check": {"sales_release_required": true, "contact_email_check": true}, '
    '"notification_mappings": {}}'
)

_UPGRADE = [
    # the seeded version is authored by the system user (a foreign key): a database that lost it
    # (the release migrations restore it the same way) must not fail this revision
    """
INSERT INTO onboard."user" (uid, user_type, email, display_name, status)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'internal', 'workflow-engine@system.invalid',
        'Workflow engine', 'disabled')
ON CONFLICT (uid) DO NOTHING
""",
    r"""
CREATE TABLE IF NOT EXISTS config.onboarding_settings (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  version_no                     integer NOT NULL,
  settings                       jsonb NOT NULL,
  status                         text NOT NULL,
  is_current                     boolean NOT NULL DEFAULT false,
  hold_reason                    text,
  base_version_no                integer,
  decision_reason                text,
  decided_by                     uuid,
  decided_at                     timestamptz,
  CONSTRAINT onboarding_settings_pk PRIMARY KEY (uid),
  CONSTRAINT onboarding_settings_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_settings_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_settings_decided_by_fk FOREIGN KEY (decided_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_settings_version_no_uk UNIQUE (version_no),
  CONSTRAINT onboarding_settings_version_no_ck CHECK (version_no >= 1),
  CONSTRAINT onboarding_settings_settings_ck CHECK (jsonb_typeof(settings) = 'object'),
  CONSTRAINT onboarding_settings_status_ck CHECK (status IN ('current', 'superseded', 'held', 'rejected')),
  CONSTRAINT onboarding_settings_is_current_ck CHECK (is_current = (status = 'current')),
  CONSTRAINT onboarding_settings_decided_by_ck CHECK (status <> 'current' OR decided_by IS NULL OR decided_by <> created_by),
  CONSTRAINT onboarding_settings_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    # one current version
    r"""
CREATE UNIQUE INDEX IF NOT EXISTS onboarding_settings_one_current_uk
  ON config.onboarding_settings (is_current) WHERE is_current
""",
    "DROP TRIGGER IF EXISTS onboarding_settings_set_updated_at ON config.onboarding_settings",
    r"""
CREATE TRIGGER onboarding_settings_set_updated_at BEFORE UPDATE ON config.onboarding_settings
  FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    # version 1 is what the application had in code, so nothing changes until a save
    f"""
INSERT INTO config.onboarding_settings
  (created_by, updated_by, version_no, settings, status, is_current)
SELECT '{_SYSTEM}', '{_SYSTEM}', 1, '{_DEFAULTS}'::jsonb, 'current', true
WHERE NOT EXISTS (SELECT 1 FROM config.onboarding_settings)
""",
    # a save on or after this date is held for a second person (UTC, start of the day)
    f"""
INSERT INTO config.config_parameter (created_by, updated_by, param_key, config_scope, value_text, unit)
SELECT '{_SYSTEM}', '{_SYSTEM}', 'onboarding_settings_freeze_from', 'foundation', '2027-02-03', 'date'
WHERE NOT EXISTS (
  SELECT 1 FROM config.config_parameter
  WHERE param_key = 'onboarding_settings_freeze_from' AND config_scope = 'foundation')
""",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS config.onboarding_settings")
    op.execute(
        "DELETE FROM config.config_parameter "
        "WHERE param_key = 'onboarding_settings_freeze_from' AND config_scope = 'foundation'"
    )
