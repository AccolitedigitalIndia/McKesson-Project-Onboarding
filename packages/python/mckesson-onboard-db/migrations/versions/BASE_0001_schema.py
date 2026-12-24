"""Database migration (Alembic), not a test: creates the whole schema of the database.

The baseline. It replaces the 72 revisions ``0001`` to ``WF24_0001`` that built the schema step by
step (kept, unchanged, in ``migrations/archive/``). Two files in ``migrations/baseline/`` hold the end
state of that chain, and this revision runs them in this order:

1. ``0001_tables.sql``: schemas, the ``btree_gist`` extension, functions, tables, constraints and
   triggers.
2. ``0002_indexes.sql``: every index.

A database that was already at ``WF24_0001`` (the head of the old chain) is at the head of this
chain too: nothing runs on it. A database behind that head must first be brought to it with the
release that still has the old revisions.

The downgrade drops the four schemas the baseline created and the six customer tables it put in
``public`` (the extension is left, as other objects may use it).

Revision ID: BASE_0001
Revises:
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

revision = "BASE_0001"
down_revision = None
branch_labels = None
depends_on = None

_FILES = ("0001_tables.sql", "0002_indexes.sql")


def upgrade() -> None:
    for name in _FILES:
        for statement in split_statements((_BASELINE_DIR / name).read_text(encoding="utf-8")):
            op.execute(statement)


# The tables the baseline puts in ``public`` (the customer records), dropped with CASCADE.
_PUBLIC_TABLES = (
    "customer_addresses",
    "customer_contacts",
    "customer_insights",
    "customer_users",
    "regulatory_verifications",
    "customers",
)


def downgrade() -> None:
    for schema in ("runtime", "config", "audit", "onboard"):
        op.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    for table in _PUBLIC_TABLES:
        op.execute(f"DROP TABLE IF EXISTS public.{table} CASCADE")
