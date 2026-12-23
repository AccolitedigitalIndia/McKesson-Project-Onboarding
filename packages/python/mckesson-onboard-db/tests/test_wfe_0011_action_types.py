"""WFE_0011 lists the action types as text, because a migration is frozen once released. The list
must stay the Python enum (``EventActionType``): a type added to the enum without a migration, or
the reverse, is found here without a database. (The itest ``test_workflow_schema`` compares the
enum with the live constraint at head.)"""

from __future__ import annotations

import importlib
import re

from mckesson_db.workflow_constants import EventActionType

migration = importlib.import_module("migrations.versions.WFE_0011_check_start_event")


def _types(text: str) -> set[str]:
    return set(re.findall(r"'([a-z_]+)'", text))


def test_the_types_the_migration_allows_are_the_enum_it_is_released_with() -> None:
    assert _types(migration._NEW) == {t.value for t in EventActionType}


def test_the_new_type_is_the_only_one_it_adds() -> None:
    assert _types(migration._NEW) - _types(migration._OLD) == {"check_start_event"}
