# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

MK2-03-02: the document upload rules and the intake wizard are held as data (``config``), in the
tables the OnBoard data model (data dictionary run 2026-12-15-ExtensionModel2) defines for them.

* ``config.document_type_version``: the rules of one **document type** (the largest file and the
  accepted content types, as a regular expression). The limit depends on the document type, not on
  the portal. A row is a version: it starts as ``draft`` and an administrator publishes it. Publishing
  retires the version that was published before (``status`` retired, ``valid_to`` set), so an earlier
  version stays readable and an upload can record the version that applied. At most one version of a
  type is published (a partial unique index). Every existing document type gets a published version
  1 here (10 MB; PDF, DOC, DOCX, PNG, JPEG), so nothing changes until an administrator publishes
  another. A document type with no published version refuses uploads (the customer API answers 503).
* ``config.wizard_step`` and ``config.wizard_step_field``: the pages of the customer intake wizard
  of a customer type and the data fields each page asks, in order. Two columns go beyond the data
  dictionary and are noted here: ``kind`` (a page asks questions, or shows the documents the
  customer type requires, which stay in ``config.document_requirement``) and ``version_no`` (one
  number for the whole set of pages published together, so a client can tell a change).
* ``runtime.onboarding_case_document.document_type_version_uid``: which rule version applied when
  the file was received (the column the data dictionary lists as added by this extension).

* ``customers.tenant_uid``: the tenant of a customer, as a link. An upload is filed under its
  customer's tenant; before this the tenant was worked out from the spelling of the customer code.
  Existing customers are linked here once, by that spelling; ``seed_customer_tenants.py`` links the
  ones added later. A customer with no link cannot upload a document (404).

The data dictionary asks that a person who approves must not be the person who created the row.
The application enforces that, for every editor of the draft; the seeded version 1 is created and
approved by the system user, so the database has no check for it.

A document type added after this revision has no rule, so its uploads are refused until one person
saves a rule and another publishes it (configurator-service README, "Portal settings").

Every change is also written to ``config.config_change_log`` by the application (who, what, when).
No personal data lives here.

Safe to repeat: the release retry Job stamps the database back and upgrades again, which runs this
revision a second time on a database that already has the tables. The seed is inserted only for a
document type that has no version yet.

Revision ID: MK203_0001
Revises: PERM_0002
"""

from alembic import op

revision = "MK203_0001"
down_revision = "PERM_0002"
branch_labels = None
depends_on = None

# The system user (the application's SYSTEM_USER_UID constant), written out: a migration is a frozen
# snapshot and imports nothing from the application. The other release seeds use the same uid.
_SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"

# What the customer API had written in code before there were settings: 10 MB; PDF, DOC, DOCX, PNG, JPEG.
_DEFAULT_RULE = (
    "^(application/pdf|application/msword|"
    "application/vnd\\.openxmlformats-officedocument\\.wordprocessingml\\.document|"
    "image/png|image/jpeg)$"
)

_COMMON = """
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
"""

_UPGRADE = [
    # ------------------------------------------------------------------ document type version
    f"""
CREATE TABLE IF NOT EXISTS config.document_type_version (
{_COMMON}
  document_type_uid              uuid NOT NULL,
  version_no                     integer NOT NULL,
  content_type_rule              text NOT NULL DEFAULT '^(application/pdf|image/(png|jpeg))$',
  max_file_size_bytes            bigint NOT NULL,
  coverage_months                integer,
  esign_template_ref             text,
  ai_check_enabled               boolean NOT NULL DEFAULT false,
  status                         text NOT NULL DEFAULT 'draft',
  approved_by                    uuid,
  approved_at                    timestamptz,
  valid_from                     date NOT NULL DEFAULT CURRENT_DATE,
  valid_to                       date,
  CONSTRAINT document_type_version_pk PRIMARY KEY (uid),
  CONSTRAINT document_type_version_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT document_type_version_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT document_type_version_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user" (uid),
  CONSTRAINT document_type_version_document_type_uid_fk FOREIGN KEY (document_type_uid) REFERENCES config.document_type (uid),
  CONSTRAINT document_type_version_type_version_uk UNIQUE (document_type_uid, version_no),
  CONSTRAINT document_type_version_version_no_ck CHECK (version_no >= 1),
  CONSTRAINT document_type_version_max_size_ck CHECK (max_file_size_bytes > 0),
  CONSTRAINT document_type_version_rule_ck CHECK (content_type_rule <> ''),
  CONSTRAINT document_type_version_coverage_ck CHECK (coverage_months IS NULL OR coverage_months > 0),
  CONSTRAINT document_type_version_status_ck CHECK (status IN ('draft', 'in_review', 'approved', 'published', 'retired')),
  CONSTRAINT document_type_version_status_ck2 CHECK (status NOT IN ('approved', 'published') OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
  CONSTRAINT document_type_version_valid_ck CHECK (valid_to IS NULL OR valid_to >= valid_from),
  CONSTRAINT document_type_version_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    # one published version per document type
    r"""
CREATE UNIQUE INDEX IF NOT EXISTS document_type_version_one_published_uk
  ON config.document_type_version (document_type_uid) WHERE status = 'published'
""",
    # one open draft per document type
    r"""
CREATE UNIQUE INDEX IF NOT EXISTS document_type_version_one_draft_uk
  ON config.document_type_version (document_type_uid) WHERE status = 'draft'
""",
    "DROP TRIGGER IF EXISTS document_type_version_set_updated_at ON config.document_type_version",
    r"""
CREATE TRIGGER document_type_version_set_updated_at BEFORE UPDATE ON config.document_type_version
  FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    # version 1 of every document type is what the customer API had in code
    f"""
INSERT INTO config.document_type_version
  (created_by, updated_by, document_type_uid, version_no, content_type_rule, max_file_size_bytes,
   status, approved_by, approved_at)
SELECT '{_SYSTEM}', '{_SYSTEM}', t.uid, 1, '{_DEFAULT_RULE}', 10000000,
       'published', '{_SYSTEM}', now()
FROM config.document_type t
WHERE NOT EXISTS (SELECT 1 FROM config.document_type_version v WHERE v.document_type_uid = t.uid)
""",
    # ------------------------------------------------------------------------------ wizard step
    f"""
CREATE TABLE IF NOT EXISTS config.wizard_step (
{_COMMON}
  config_scope                   text NOT NULL,
  customer_type_uid              uuid,
  step_key                       text NOT NULL,
  name                           text NOT NULL,
  position                       integer NOT NULL,
  is_enabled                     boolean NOT NULL DEFAULT true,
  kind                           text NOT NULL DEFAULT 'questions',
  version_no                     integer NOT NULL DEFAULT 1,
  status                         text NOT NULL DEFAULT 'draft',
  approved_by                    uuid,
  approved_at                    timestamptz,
  CONSTRAINT wizard_step_pk PRIMARY KEY (uid),
  CONSTRAINT wizard_step_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT wizard_step_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT wizard_step_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user" (uid),
  CONSTRAINT wizard_step_customer_type_uid_fk FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type (uid),
  CONSTRAINT wizard_step_config_scope_ck CHECK (config_scope IN ('foundation', 'provider', 'scs')),
  CONSTRAINT wizard_step_step_key_ck CHECK (step_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT wizard_step_position_ck CHECK (position >= 1),
  CONSTRAINT wizard_step_kind_ck CHECK (kind IN ('questions', 'documents')),
  CONSTRAINT wizard_step_version_no_ck CHECK (version_no >= 1),
  CONSTRAINT wizard_step_status_ck CHECK (status IN ('draft', 'in_review', 'approved', 'published', 'retired')),
  CONSTRAINT wizard_step_status_ck2 CHECK (status NOT IN ('approved', 'published') OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
  CONSTRAINT wizard_step_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    # one published page per key and customer type
    r"""
CREATE UNIQUE INDEX IF NOT EXISTS wizard_step_published_key_uk
  ON config.wizard_step (config_scope, coalesce(customer_type_uid, '00000000-0000-0000-0000-000000000000'::uuid), step_key)
  WHERE status = 'published'
""",
    "DROP TRIGGER IF EXISTS wizard_step_set_updated_at ON config.wizard_step",
    r"""
CREATE TRIGGER wizard_step_set_updated_at BEFORE UPDATE ON config.wizard_step
  FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    f"""
CREATE TABLE IF NOT EXISTS config.wizard_step_field (
{_COMMON}
  wizard_step_uid                uuid NOT NULL,
  data_field_uid                 uuid NOT NULL,
  position                       integer NOT NULL,
  is_required                    boolean NOT NULL DEFAULT true,
  CONSTRAINT wizard_step_field_pk PRIMARY KEY (uid),
  CONSTRAINT wizard_step_field_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT wizard_step_field_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT wizard_step_field_wizard_step_uid_fk FOREIGN KEY (wizard_step_uid) REFERENCES config.wizard_step (uid),
  CONSTRAINT wizard_step_field_data_field_uid_fk FOREIGN KEY (data_field_uid) REFERENCES config.data_field (uid),
  CONSTRAINT wizard_step_field_step_field_uk UNIQUE (wizard_step_uid, data_field_uid),
  CONSTRAINT wizard_step_field_position_ck CHECK (position >= 1),
  CONSTRAINT wizard_step_field_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    "DROP TRIGGER IF EXISTS wizard_step_field_set_updated_at ON config.wizard_step_field",
    r"""
CREATE TRIGGER wizard_step_field_set_updated_at BEFORE UPDATE ON config.wizard_step_field
  FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    # ---------------------------------------------- the rule version that applied to an upload
    r"""
ALTER TABLE runtime.onboarding_case_document
  ADD COLUMN IF NOT EXISTS document_type_version_uid uuid
""",
    "ALTER TABLE runtime.onboarding_case_document "
    "DROP CONSTRAINT IF EXISTS onboarding_case_document_document_type_version_uid_fk",
    r"""
ALTER TABLE runtime.onboarding_case_document
  ADD CONSTRAINT onboarding_case_document_document_type_version_uid_fk
  FOREIGN KEY (document_type_version_uid) REFERENCES config.document_type_version (uid)
""",
    # ------------------------------------------------------------- the tenant of a customer
    "ALTER TABLE public.customers ADD COLUMN IF NOT EXISTS tenant_uid uuid",
    "ALTER TABLE public.customers DROP CONSTRAINT IF EXISTS customers_tenant_uid_fk",
    "ALTER TABLE public.customers ADD CONSTRAINT customers_tenant_uid_fk "
    "FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid)",
    "CREATE UNIQUE INDEX IF NOT EXISTS customers_tenant_uid_uk ON public.customers (tenant_uid)",
    r"""
UPDATE public.customers c SET tenant_uid = t.uid
  FROM onboard.tenant t
 WHERE c.tenant_uid IS NULL AND t.tenant_type = 'external'
   AND c.customer_code = 'cust-' || lower(replace(t.tenant_code, '_', '-'))
""",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("ALTER TABLE public.customers DROP COLUMN IF EXISTS tenant_uid")
    op.execute(
        "ALTER TABLE runtime.onboarding_case_document "
        "DROP CONSTRAINT IF EXISTS onboarding_case_document_document_type_version_uid_fk"
    )
    op.execute(
        "ALTER TABLE runtime.onboarding_case_document DROP COLUMN IF EXISTS document_type_version_uid"
    )
    op.execute("DROP TABLE IF EXISTS config.wizard_step_field")
    op.execute("DROP TABLE IF EXISTS config.wizard_step")
    op.execute("DROP TABLE IF EXISTS config.document_type_version")
