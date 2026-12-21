"""The runner reads and writes only its own ``runtime`` schema: the ``config`` schema (the workflow
definition and the catalogues) is the configurator-service's, read through ``app.config_client``.

This fails if any SQL string in the runner names a ``config`` table (a read too), or if the runner
reads the database catalogue (``information_schema``, ``pg_catalog``) to find one out.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "app"
SQL = re.compile(
    r"\b(FROM|JOIN|INTO|UPDATE|DELETE\s+FROM|TABLE|USING)\s+config\s*\.", re.IGNORECASE
)
CATALOGUE = re.compile(r"\b(information_schema|pg_catalog)\b", re.IGNORECASE)


def _strings() -> list[tuple[str, int, str]]:
    found = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.append((str(path.relative_to(SRC)), node.lineno, node.value))
    return found


def test_no_sql_of_the_runner_names_a_config_table() -> None:
    assert [f"{p}:{n}" for p, n, s in _strings() if SQL.search(s)] == []


def test_the_runner_does_not_read_the_database_catalogue() -> None:
    assert [f"{p}:{n}" for p, n, s in _strings() if CATALOGUE.search(s)] == []
