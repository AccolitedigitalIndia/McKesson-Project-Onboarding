"""How Alembic compares the models with the database.

One definition, used by ``migrations/env.py`` and by the tests, so ``alembic check`` and the test
suite can never disagree about what counts as drift.

Only the ``onboard`` schema is compared. The older tables in ``public`` (customers, customer_users
and so on) are defined by the bff-customer service, not by these models; without this filter
autogenerate would propose dropping them.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from mckesson_db.constants import SCHEMA


def include_name(name: str | None, type_: str, parent_names: Mapping[str, str | None]) -> bool:
    if type_ == "schema":
        return name == SCHEMA
    return True


COMPARE_OPTIONS: dict[str, Any] = {
    "include_schemas": True,
    "include_name": include_name,
    "compare_type": True,
    "compare_server_default": True,
}
