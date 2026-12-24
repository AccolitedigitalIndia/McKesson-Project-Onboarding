# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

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


Since the baseline (BASE_0001) the schema part of this revision is in the baseline; only its
data part is kept here, so the order of the data changes stays what it was.
Kept here: the published version 1 of every document type, and the link of each customer to its tenant.

Revision ID: MK203_0001
Revises: ASSIGN_0001
"""


from alembic import op

revision = "MK203_0001"
down_revision = "ASSIGN_0001"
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

_UPGRADE = [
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
    # The rows go with the tables when the baseline is downgraded; nothing to undo on their own.
    pass
