"""The splitter that the integration tests use to run the insert scripts one statement at a time."""

from __future__ import annotations

from testing.sql_files import statements


def test_it_splits_at_semicolons() -> None:
    assert statements("SELECT 1; SELECT 2;\nSELECT 3") == ["SELECT 1", "SELECT 2", "SELECT 3"]


def test_a_comment_outside_a_string_is_dropped() -> None:
    assert statements("-- a header\nSELECT 1; -- trailing\nSELECT 2;") == ["SELECT 1", "SELECT 2"]


def test_a_semicolon_inside_a_string_does_not_split() -> None:
    assert statements("SELECT 'a; b'; SELECT 2") == ["SELECT 'a; b'", "SELECT 2"]


def test_a_doubled_quote_stays_inside_the_string() -> None:
    assert statements("SELECT 'it''s; fine'; SELECT 2") == ["SELECT 'it''s; fine'", "SELECT 2"]


def test_dashes_inside_a_string_are_not_a_comment() -> None:
    """A rule's markup is markdown with YAML front matter: its lines start with three dashes."""
    sql = "SELECT '---\nid: x\n---\n# Title';"
    assert statements(sql) == ["SELECT '---\nid: x\n---\n# Title'"]


def test_the_real_scripts_split_into_the_statements_they_have() -> None:
    from testing.sql_files import SCRIPTS_DIR, scripts

    assert scripts(), f"no scripts found in {SCRIPTS_DIR}"
    for path in scripts():
        parts = statements(path.read_text(encoding="utf-8"))
        assert parts, path.name
        assert all(not p.startswith("--") for p in parts), path.name
