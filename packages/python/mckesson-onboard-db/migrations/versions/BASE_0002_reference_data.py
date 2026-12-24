"""Database migration (Alembic), not a test: loads the reference data every environment has.

The rows the old chain left in every environment, production included: the four tenants, the system
user, the roles, the permissions and the role-permission mappings, the onboarding settings and the
SLA clock. They are in ``migrations/baseline/0003_reference_data.sql`` (keys by name, so a row never
depends on a uid copied from another database).

Test users and the published workflow are not here: they are the revisions after this one, which run
only where their own checks allow (dev, QA, a local database; ``APPLY_WORKFLOW_RELEASES``).

Revision ID: BASE_0002
Revises: BASE_0001
"""

import importlib.util
from pathlib import Path

from alembic import op

_BASELINE_DIR = Path(__file__).resolve().parent.parent / "baseline"
_spec = importlib.util.spec_from_file_location("baseline_sql_script", _BASELINE_DIR / "sql_script.py")
assert _spec is not None and _spec.loader is not None
_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_script)
split_statements = _script.split_statements

revision = "BASE_0002"
down_revision = "BASE_0001"
branch_labels = None
depends_on = None

_FILE = _BASELINE_DIR / "0003_reference_data.sql"


def upgrade() -> None:
    for statement in split_statements(_FILE.read_text(encoding="utf-8")):
        op.execute(statement)


def downgrade() -> None:
    # The rows hold the system user and the tenants every other table points at: removing them alone
    # would break the schema, so a downgrade goes back through BASE_0001 (which drops the schemas).
    pass
