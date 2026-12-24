# ruff: noqa: E501
"""Database migration (Alembic), not a test: the department case view (templates the admin edits).

Staff task assignment, phase 2/3: a department user sees a partial view of a case. What the view
shows is data, not code:

* ``config.case_view_template``: one view per code and version (``draft`` -> ``published`` ->
  ``superseded``). Holds the header fields every viewer sees (a JSON list of keys).
* ``config.case_view_field``: the data fields a template shows, in order.
* ``config.case_view_role``: which template a role gets (one template per role).

No template is seeded here: the default templates (one per department) name data fields, which a
workflow release creates, so the release seeds them (TASK_0004). Only
fields that are not personal data and not ``confidential``/``restricted`` can be shown to a
department; the API enforces that when a draft is saved and when it is published (the classification
of the sensitive fields is still to be decided: until a field is classified ``public`` or
``internal`` it cannot be added).

No permission is added: the routes that edit the templates need ``roles.manage``, the administrator's
permission (the same as the Runner), which production still maps to nobody.

Revision ID: TASK_0002
Revises: TASK_0001
"""

from alembic import op

revision = "TASK_0002"
down_revision = "TASK_0001"
branch_labels = None
depends_on = None

_COMMON = """
  uid         uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  created_by  uuid NOT NULL,
  updated_by  uuid NOT NULL,
"""
_UPGRADE = [
    f"""
CREATE TABLE config.case_view_template ({_COMMON}
  code          text NOT NULL,
  version_no    integer NOT NULL,
  status        text NOT NULL DEFAULT 'draft',
  name          text NOT NULL,
  department    text,
  header_fields jsonb NOT NULL DEFAULT '[]'::jsonb,
  published_at  timestamptz,
  published_by  uuid,
  CONSTRAINT case_view_template_pk PRIMARY KEY (uid),
  CONSTRAINT case_view_template_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT case_view_template_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT case_view_template_published_by_fk FOREIGN KEY (published_by) REFERENCES onboard."user" (uid),
  CONSTRAINT case_view_template_code_version_uk UNIQUE (code, version_no),
  CONSTRAINT case_view_template_code_ck CHECK (code ~ '^[a-z0-9_]+$'),
  CONSTRAINT case_view_template_status_ck CHECK (status IN ('draft', 'published', 'superseded'))
)
""",
    "CREATE UNIQUE INDEX case_view_template_one_draft ON config.case_view_template (code) WHERE status = 'draft'",
    "CREATE UNIQUE INDEX case_view_template_one_published ON config.case_view_template (code) WHERE status = 'published'",
    f"""
CREATE TABLE config.case_view_field ({_COMMON}
  template_uid   uuid NOT NULL,
  data_field_uid uuid NOT NULL,
  position       integer NOT NULL,
  CONSTRAINT case_view_field_pk PRIMARY KEY (uid),
  CONSTRAINT case_view_field_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT case_view_field_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT case_view_field_template_fk FOREIGN KEY (template_uid) REFERENCES config.case_view_template (uid) ON DELETE CASCADE,
  CONSTRAINT case_view_field_data_field_fk FOREIGN KEY (data_field_uid) REFERENCES config.data_field (uid),
  CONSTRAINT case_view_field_pair_uk UNIQUE (template_uid, data_field_uid)
)
""",
    f"""
CREATE TABLE config.case_view_role ({_COMMON}
  role          text NOT NULL,
  template_code text NOT NULL,
  CONSTRAINT case_view_role_pk PRIMARY KEY (uid),
  CONSTRAINT case_view_role_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT case_view_role_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT case_view_role_role_uk UNIQUE (role)
)
""",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for table in ("case_view_role", "case_view_field", "case_view_template"):
        op.execute(f"DROP TABLE IF EXISTS config.{table}")
