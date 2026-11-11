"""The seed file and its loader, without a database."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from app.db.models import FactKind
from app.seed import DEFAULT_FILE, SeedError, load_definitions, main

from tests.sample_rules import CATEGORIES, SAMPLE_RULES


def test_seed_file_is_valid_and_names_are_unique() -> None:
    definitions = load_definitions(DEFAULT_FILE)
    names = [d.name for d in definitions]
    assert len(names) == len(set(names)) >= 38


def test_seed_file_covers_every_name_the_sample_rules_use_or_produce() -> None:
    by_name = {d.name: d for d in load_definitions(DEFAULT_FILE)}
    used = set().union(*(uses for uses, _ in SAMPLE_RULES.values()))
    produced = set().union(*(produces for _, produces in SAMPLE_RULES.values()))
    assert used | produced <= set(by_name), sorted((used | produced) - set(by_name))
    for name in used:
        assert by_name[name].kind in (FactKind.FACT, FactKind.BOTH), name
    for name in produced:
        assert by_name[name].kind in (FactKind.OUTCOME, FactKind.BOTH), name
    # Names that are both produced by one rule and used by another are kind "both".
    for name in used & produced:
        assert by_name[name].kind is FactKind.BOTH, name


def test_seed_file_categories_come_from_the_agreed_set() -> None:
    assert {d.category for d in load_definitions(DEFAULT_FILE)} <= CATEGORIES


def test_every_label_is_unique_ignoring_case_and_no_term_is_shared() -> None:
    # Rule prose and example-table headings are matched on label or alias, so no two
    # entries may answer to the same term. (The loader enforces it; this pins the file.)
    definitions = load_definitions(DEFAULT_FILE)
    terms = [t.lower() for d in definitions for t in (d.label, *d.aliases)]
    assert len(terms) == len(set(terms))
    assert all(d.label.strip() for d in definitions)


def test_every_choice_has_example_inside_its_allowed_values() -> None:
    for definition in load_definitions(DEFAULT_FILE):
        if definition.type.value == "choice" and definition.example is not None:
            assert definition.example in (definition.allowed_values or []), definition.name


def test_examples_look_like_their_type() -> None:
    for d in load_definitions(DEFAULT_FILE):
        if d.example is None:
            continue
        if d.type.value == "yes/no":
            assert d.example in ("Yes", "No"), d.name
        elif d.type.value == "number":
            float(d.example)
        elif d.type.value == "money":
            assert d.example.startswith("$"), d.name
        elif d.type.value == "date":
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.example), d.name


def test_outcomes_are_not_collected_at_intake() -> None:
    # An outcome is produced by a rule, never asked of the customer.
    for d in load_definitions(DEFAULT_FILE):
        if d.kind is FactKind.OUTCOME:
            assert d.collected_at_intake is False, d.name


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "facts.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def entry(name: str, label: str, extra: str = "") -> str:
    return (
        f"  - {{name: {name}, label: {label}, kind: fact, type: number, category: account, "
        f"description: D.{extra}}}\n"
    )


GOOD = (
    "facts:\n"
    + entry("a_fact", "Alpha")
    + entry("b_fact", "Beta", ", related: [{name: a_fact, relationship_type: derived_from}]")
)


def test_loader_accepts_a_minimal_file(tmp_path: Path) -> None:
    assert [d.name for d in load_definitions(write(tmp_path, GOOD))] == ["a_fact", "b_fact"]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("not_facts: []", "top-level 'facts:' list"),
        ("facts: nope", "top-level 'facts:' list"),
        ("facts: [", "cannot read"),
        (
            "facts:\n"
            "  - {name: x, label: X, kind: fact, type: choice, category: c, description: D.}",
            "allowed_values is required",
        ),
        (
            "facts:\n  - {name: x, kind: fact, type: number, category: c, description: D.}",
            "label: Field required",
        ),
        (
            "facts:\n" + entry("x", "X") + entry("x", "Y"),
            "defined more than once",
        ),
        (
            "facts:\n" + entry("x", "X") + entry("y", "x"),
            "label 'x' is already the label of 'x'",
        ),
        (
            "facts:\n" + entry("x", "Alpha") + entry("y", "alpha"),
            "already the label of",
        ),
        (
            "facts:\n" + entry("x", "Alpha") + entry("y", "Beta", ", aliases: [alpha]"),
            "alias 'alpha' is the label of 'x'",
        ),
        (
            "facts:\n"
            + entry("x", "Alpha", ", aliases: [shared]")
            + entry("y", "Beta", ", aliases: [Shared]"),
            "also an alias of 'x'",
        ),
        (
            "facts:\n"
            + entry("x", "X", ", related: [{name: ghost, relationship_type: related_to}]"),
            "'ghost' is not defined",
        ),
        (
            "facts:\n" + entry("x", "X", ", related: [{name: x, relationship_type: related_to}]"),
            "cannot be related to itself",
        ),
    ],
)
def test_loader_rejects_bad_files_with_a_clear_message(
    tmp_path: Path, content: str, message: str
) -> None:
    with pytest.raises(SeedError, match=message):
        load_definitions(write(tmp_path, content))


def test_loader_reports_every_problem_at_once(tmp_path: Path) -> None:
    content = (
        "facts:\n"
        "  - {name: Bad-Name, label: B, kind: fact, type: number, category: c, description: D.}\n"
        "  - {name: ok_name, label: O, kind: nope, type: number, category: c, description: D.}\n"
    )
    with pytest.raises(SeedError) as info:
        load_definitions(write(tmp_path, content))
    assert "Bad-Name" in str(info.value) and "ok_name" in str(info.value)


def test_cli_exits_2_without_database_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main([]) == 2
    assert "DATABASE_URL is not set" in capsys.readouterr().err


def test_cli_validates_the_file_before_touching_the_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The URL points nowhere: exit code 1 (not a connection error) proves the
    # file was rejected before any connection was attempted.
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:nothing@127.0.0.1:1/unreachable")
    bad = write(tmp_path, "facts:\n  - {name: Bad-Name}")
    assert main(["--file", str(bad)]) == 1
    assert "invalid fact definitions" in capsys.readouterr().err
