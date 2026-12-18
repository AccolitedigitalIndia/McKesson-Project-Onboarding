"""The runtime models (``RuntimeBase``) as Python objects. No database."""

from __future__ import annotations

from mckesson_db.base import RuntimeBase
from mckesson_db.models import OnboardingCase, Task
from sqlalchemy.orm import configure_mappers


def test_runtime_metadata_names_no_table_outside_itself() -> None:
    """``onboard.user`` is in ``Base.metadata``: a runtime foreign key to it would make
    ``create_all``, flush ordering and model checks raise ``NoReferencedTableError``."""
    configure_mappers()
    for table in RuntimeBase.metadata.tables.values():
        for fk in table.foreign_keys:
            assert fk.column.table.metadata is RuntimeBase.metadata, fk.target_fullname
    # Sorting resolves every foreign key: it raises if one names a table it cannot find.
    assert {t.name for t in RuntimeBase.metadata.sorted_tables} >= {"onboarding_case", "task"}


def test_runtime_tables_keep_the_audit_columns() -> None:
    for model in (OnboardingCase, Task):
        table = model.__table__
        for name in ("created_by", "updated_by"):
            column = table.c[name]
            assert not column.nullable
            assert not column.foreign_keys
