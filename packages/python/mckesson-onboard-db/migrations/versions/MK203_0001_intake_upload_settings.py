# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

MK2-03-02: the intake settings and the document upload settings are held as data (``config``).

* ``config.intake_settings``: the steps of the customer intake wizard, one set per customer type.
  A step has a key, a title and either questions (each names a ``config.data_field``) or documents
  (each names a ``config.document_type``). Settings are **versioned**: a save never changes a row,
  it adds the next ``version_no`` and moves ``is_current``, so an earlier version stays readable
  (an onboarding already in flight can keep the version it started with). At most one row per
  customer type is current (a partial unique index).
* ``config.document_upload_settings``: the rules for an uploaded document, one set for the whole
  portal: the largest file (bytes) and the allowed content types. Same versioning, one current row.
  Version 1 is seeded with what the customer API had written in code (10 MB; PDF, DOC, DOCX, PNG,
  JPEG), so nothing changes until an administrator saves new settings.

There is no intake settings row until an administrator saves one: the customer API answers 404 for
a customer type with none, and the wizard keeps its built-in steps.

Every change is also written to ``config.config_change_log`` by the application (who, what, when).
No personal data lives here.

Both steps are safe to repeat: the release retry Job stamps the database back and upgrades again,
which runs this revision a second time on a database that already has the tables. The seed is
inserted only when the table is empty.

Revision ID: MK203_0001
Revises: PWLOGIN_0003
"""

from alembic import op

revision = "MK203_0001"
down_revision = "PWLOGIN_0003"
branch_labels = None
depends_on = None

# The system user (the application's SYSTEM_USER_UID constant), written out: a migration is a frozen
# snapshot and imports nothing from the application. The other release seeds use the same uid.
_SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"

_UPGRADE = [
    r"""
CREATE TABLE IF NOT EXISTS config.intake_settings (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  customer_type_uid              uuid NOT NULL,
  version_no                     integer NOT NULL,
  steps                          jsonb NOT NULL,
  is_current                     boolean NOT NULL DEFAULT true,
  CONSTRAINT intake_settings_pk PRIMARY KEY (uid),
  CONSTRAINT intake_settings_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT intake_settings_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT intake_settings_customer_type_uid_fk FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type (uid),
  CONSTRAINT intake_settings_customer_type_uid_version_no_uk UNIQUE (customer_type_uid, version_no),
  CONSTRAINT intake_settings_version_no_ck CHECK (version_no >= 1),
  CONSTRAINT intake_settings_steps_ck CHECK (jsonb_typeof(steps) = 'array'),
  CONSTRAINT intake_settings_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    # one current version per customer type
    r"""
CREATE UNIQUE INDEX IF NOT EXISTS intake_settings_one_current_uk
  ON config.intake_settings (customer_type_uid) WHERE is_current
""",
    "DROP TRIGGER IF EXISTS intake_settings_set_updated_at ON config.intake_settings",
    r"""
CREATE TRIGGER intake_settings_set_updated_at BEFORE UPDATE ON config.intake_settings
  FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TABLE IF NOT EXISTS config.document_upload_settings (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  version_no                     integer NOT NULL,
  max_file_bytes                 bigint NOT NULL,
  allowed_content_types          text[] NOT NULL,
  is_current                     boolean NOT NULL DEFAULT true,
  CONSTRAINT document_upload_settings_pk PRIMARY KEY (uid),
  CONSTRAINT document_upload_settings_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT document_upload_settings_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT document_upload_settings_version_no_uk UNIQUE (version_no),
  CONSTRAINT document_upload_settings_version_no_ck CHECK (version_no >= 1),
  CONSTRAINT document_upload_settings_max_file_bytes_ck CHECK (max_file_bytes > 0),
  CONSTRAINT document_upload_settings_content_types_ck CHECK (cardinality(allowed_content_types) >= 1),
  CONSTRAINT document_upload_settings_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    # one current version for the whole portal
    r"""
CREATE UNIQUE INDEX IF NOT EXISTS document_upload_settings_one_current_uk
  ON config.document_upload_settings (is_current) WHERE is_current
""",
    "DROP TRIGGER IF EXISTS document_upload_settings_set_updated_at ON config.document_upload_settings",
    r"""
CREATE TRIGGER document_upload_settings_set_updated_at BEFORE UPDATE ON config.document_upload_settings
  FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    # version 1 is what the customer API had in code, so nothing changes until a save
    f"""
INSERT INTO config.document_upload_settings
  (created_by, updated_by, version_no, max_file_bytes, allowed_content_types)
SELECT '{_SYSTEM}', '{_SYSTEM}', 1, 10000000,
  ARRAY['application/pdf', 'application/msword',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'image/png', 'image/jpeg']
WHERE NOT EXISTS (SELECT 1 FROM config.document_upload_settings)
""",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS config.document_upload_settings")
    op.execute("DROP TABLE IF EXISTS config.intake_settings")
