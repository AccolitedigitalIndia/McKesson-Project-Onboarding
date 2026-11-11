"""The seed loader against real PostgreSQL: idempotency and the rules it must never break."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from alembic.config import Config
from app.seed import DEFAULT_FILE, load_definitions, main
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

SEEDED = len(load_definitions(DEFAULT_FILE))
LINKS = sum(len(d.related) for d in load_definitions(DEFAULT_FILE))

# Column positions in `_snapshot` rows.
ID, NAME, DESCRIPTION, SOURCE, UPDATED_AT, LABEL, ALIASES = 0, 1, 5, 8, 10, 11, 12


async def _snapshot(conn: AsyncConnection) -> list[tuple[Any, ...]]:
    rows = await conn.execute(
        text(
            "SELECT id, name, kind, type, category, description, example, allowed_values, "
            "source, created_at, updated_at, label, aliases, collected_at_intake, "
            "downstream_systems FROM facts ORDER BY name"
        )
    )
    return [tuple(r) for r in rows]


async def _count(conn: AsyncConnection) -> tuple[int, int]:
    facts = (await conn.execute(text("SELECT count(*) FROM facts"))).scalar_one()
    links = (await conn.execute(text("SELECT count(*) FROM fact_relationships"))).scalar_one()
    return facts, links


def edited_copy(tmp_path: Path, edit: Callable[[list[dict[str, Any]]], None]) -> Path:
    data = yaml.safe_load(DEFAULT_FILE.read_text(encoding="utf-8"))
    edit(data["facts"])
    path = tmp_path / "facts.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def insert_admin_fact(db_runner: Callable[..., Any], name: str, label: str, desc: str) -> None:
    db_runner(
        lambda conn: conn.execute(
            text(
                "INSERT INTO facts (name, label, kind, type, category, description, source) "
                "VALUES (:name, :label, 'fact', 'number', 'account', :desc, 'admin')"
            ),
            {"name": name, "label": label, "desc": desc},
        )
    )


def test_first_run_loads_everything_and_second_run_changes_nothing(
    migrated_database: Config,
    db_runner: Callable[..., Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([]) == 0
    assert db_runner(_count) == (SEEDED, LINKS)
    assert f"{SEEDED} inserted, 0 updated, 0 unchanged" in capsys.readouterr().out
    first = db_runner(_snapshot)
    assert all(row[LABEL] for row in first)  # every seeded fact has a label

    assert main([]) == 0
    assert f"0 inserted, 0 updated, {SEEDED} unchanged; links +0 -0" in capsys.readouterr().out
    # Ids and updated_at too: unchanged rows are not written at all.
    assert db_runner(_snapshot) == first


def test_an_edit_updates_only_that_row_and_moves_its_updated_at(
    migrated_database: Config,
    db_runner: Callable[..., Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([]) == 0
    before = {row[NAME]: row for row in db_runner(_snapshot)}

    def edit(facts: list[dict[str, Any]]) -> None:
        next(f for f in facts if f["name"] == "est_drug_spend")["description"] = "Edited."

    capsys.readouterr()
    assert main(["--file", str(edited_copy(tmp_path, edit))]) == 0
    assert f"0 inserted, 1 updated, {SEEDED - 1} unchanged" in capsys.readouterr().out
    after = {row[NAME]: row for row in db_runner(_snapshot)}
    assert after["est_drug_spend"][DESCRIPTION] == "Edited."
    assert after["est_drug_spend"][UPDATED_AT] > before["est_drug_spend"][UPDATED_AT]
    assert after["est_drug_spend"][ID] == before["est_drug_spend"][ID]  # same id
    assert {n: r for n, r in after.items() if n != "est_drug_spend"} == {
        n: r for n, r in before.items() if n != "est_drug_spend"
    }


def test_label_and_alias_edits_are_loaded(
    migrated_database: Config, db_runner: Callable[..., Any], tmp_path: Path
) -> None:
    assert main([]) == 0

    def edit(facts: list[dict[str, Any]]) -> None:
        fact = next(f for f in facts if f["name"] == "est_drug_spend")
        fact["label"] = "Projected drug spend"
        fact["aliases"] = ["projected spend"]

    assert main(["--file", str(edited_copy(tmp_path, edit))]) == 0
    row = {r[NAME]: r for r in db_runner(_snapshot)}["est_drug_spend"]
    assert row[LABEL] == "Projected drug spend" and row[ALIASES] == ["projected spend"]


def test_links_follow_the_yaml(
    migrated_database: Config, db_runner: Callable[..., Any], tmp_path: Path
) -> None:
    assert main([]) == 0

    def drop_links(facts: list[dict[str, Any]]) -> None:
        next(f for f in facts if f["name"] == "customer_group_count").pop("related")

    assert main(["--file", str(edited_copy(tmp_path, drop_links))]) == 0
    assert db_runner(_count) == (SEEDED, LINKS - 1)
    assert main([]) == 0  # putting it back in the YAML restores it
    assert db_runner(_count) == (SEEDED, LINKS)


def test_removed_yaml_entries_are_reported_as_orphans_and_kept(
    migrated_database: Config,
    db_runner: Callable[..., Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([]) == 0

    def remove(facts: list[dict[str, Any]]) -> None:
        facts[:] = [f for f in facts if f["name"] != "priority"]

    capsys.readouterr()
    assert main(["--file", str(edited_copy(tmp_path, remove))]) == 0
    assert "priority" in capsys.readouterr().err
    assert db_runner(_count)[0] == SEEDED  # nothing deleted


def test_admin_facts_survive_a_reseed_and_are_never_modified(
    migrated_database: Config, db_runner: Callable[..., Any]
) -> None:
    insert_admin_fact(db_runner, "added_by_admin", "Added by admin", "Admin fact.")
    assert main([]) == 0
    assert main([]) == 0
    rows = {row[NAME]: row for row in db_runner(_snapshot)}
    assert rows["added_by_admin"][SOURCE] == "admin"
    assert rows["added_by_admin"][DESCRIPTION] == "Admin fact."
    assert len(rows) == SEEDED + 1


def test_a_name_clash_with_an_admin_fact_stops_the_load_without_changes(
    migrated_database: Config,
    db_runner: Callable[..., Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    insert_admin_fact(db_runner, "est_drug_spend", "Mine", "Mine.")
    assert main([]) == 1
    assert "never overwrites" in capsys.readouterr().err
    rows = db_runner(_snapshot)
    assert len(rows) == 1 and rows[0][DESCRIPTION] == "Mine."  # the whole load was rolled back


def test_a_label_clash_with_an_admin_fact_stops_the_load_without_changes(
    migrated_database: Config,
    db_runner: Callable[..., Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Different name, but the same label (ignoring case) as a seed entry: ambiguous for the
    # example-table column matching, and the unique index would reject it anyway.
    insert_admin_fact(db_runner, "sneaky", "ESTIMATED DRUG SPEND", "Sneaky.")
    assert main([]) == 1
    err = capsys.readouterr().err
    assert "already used by 'sneaky'" in err and "unique ignoring case" in err
    assert len(db_runner(_snapshot)) == 1  # nothing loaded


def test_two_seed_facts_swapping_labels_is_refused_and_changes_nothing(
    migrated_database: Config,
    db_runner: Callable[..., Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The unique label index is checked per statement, so a swap cannot be applied in one
    # run. The loader must fail cleanly (rolled back), not leave a half-applied file.
    assert main([]) == 0
    before = db_runner(_snapshot)

    def swap(facts: list[dict[str, Any]]) -> None:
        a = next(f for f in facts if f["name"] == "site_count")
        b = next(f for f in facts if f["name"] == "location_count")
        a["label"], b["label"] = b["label"], a["label"]
        a["aliases"], b["aliases"] = [], []  # keep the alias check out of the way

    capsys.readouterr()
    assert main(["--file", str(edited_copy(tmp_path, swap))]) == 1
    assert "the database rejected the load" in capsys.readouterr().err
    assert db_runner(_snapshot) == before


def test_an_invalid_file_changes_nothing(
    migrated_database: Config, db_runner: Callable[..., Any], tmp_path: Path
) -> None:
    assert main([]) == 0
    before = db_runner(_snapshot)

    def break_one(facts: list[dict[str, Any]]) -> None:
        facts.append(
            {
                "name": "Bad-Name",
                "label": "Bad",
                "kind": "fact",
                "type": "number",
                "category": "x",
                "description": "d",
            }
        )
        next(f for f in facts if f["name"] == "est_drug_spend")["description"] = "Should not land."

    assert main(["--file", str(edited_copy(tmp_path, break_one))]) == 1
    assert db_runner(_snapshot) == before
