import importlib.util
from pathlib import Path

_BASELINE = Path(__file__).resolve().parents[1] / "migrations" / "baseline"
# The splitter sits beside the baseline files: a migration imports no application code.
_spec = importlib.util.spec_from_file_location("baseline_sql_script", _BASELINE / "sql_script.py")
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
split_statements = _module.split_statements


def test_splits_on_semicolons_outside_quotes_and_bodies() -> None:
    script = """
    -- a comment; with a semicolon
    CREATE TABLE t (a text DEFAULT 'x;y');
    CREATE FUNCTION f() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      RETURN NEW;
    END;
    $fn$;
    INSERT INTO t VALUES ('it''s; fine') /* a; b */;
    """
    statements = split_statements(script)
    assert len(statements) == 3
    assert statements[0].startswith("CREATE TABLE t")
    assert "RETURN NEW;" in statements[1]
    assert statements[2].endswith("/* a; b */")


def test_comment_only_chunks_and_trailing_text_are_handled() -> None:
    assert split_statements("-- nothing here;\n") == []
    assert split_statements("SELECT 1") == ["SELECT 1"]


def test_baseline_files_split_into_whole_statements() -> None:
    tables = split_statements((_BASELINE / "0001_tables.sql").read_text(encoding="utf-8"))
    indexes = split_statements((_BASELINE / "0002_indexes.sql").read_text(encoding="utf-8"))
    assert len(tables) == 696
    assert len(indexes) == 85
    assert all(s.startswith("CREATE INDEX") or s.startswith("CREATE UNIQUE INDEX") for s in indexes)
    assert not any(s.startswith(("CREATE INDEX", "CREATE UNIQUE INDEX")) for s in tables)
