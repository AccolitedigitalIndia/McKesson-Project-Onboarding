# ruff: noqa: E501
"""The workflow release generator: no database, only text in and files out."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from mckesson_db import workflow_release as wr

SOURCE = wr.DEFAULT_SOURCE
# The version the local draft scripts (services/.../itests/db/v2) build: the next release freezes it.
DRAFT = 4


def test_do_update_becomes_do_nothing_and_the_rest_is_kept() -> None:
    sql = (
        "-- keep this comment; it says DO UPDATE SET and has a ; in it\n"
        "INSERT INTO t (k, v) VALUES ('a;b', 'DO UPDATE SET x') ON CONFLICT (k) DO UPDATE SET v = EXCLUDED.v, w = 'x;y';\n"
        "INSERT INTO u (k) VALUES ('c') ON CONFLICT (k) DO NOTHING;\n"
    )
    out = wr.insert_only(sql)
    assert "ON CONFLICT (k) DO NOTHING;\nINSERT INTO u" in out
    assert out.count("DO NOTHING") == 2
    assert "VALUES ('a;b', 'DO UPDATE SET x')" in out  # a string is never touched
    assert out.startswith("-- keep this comment; it says DO UPDATE SET and has a ; in it\n")
    assert "EXCLUDED" not in out


def test_a_do_update_with_returning_is_refused() -> None:
    with pytest.raises(ValueError, match="RETURNING"):
        wr.insert_only(
            "INSERT INTO t VALUES (1) ON CONFLICT (k) DO UPDATE SET v = 1 RETURNING uid;"
        )


def test_the_local_reference_scripts_have_no_do_update_left_after_the_rewrite() -> None:
    for path in SOURCE.glob("*.sql"):
        assert "DO UPDATE" not in wr.insert_only(path.read_text(encoding="utf-8")).upper().replace(
            "DO  UPDATE", "DO UPDATE"
        ), path.name


def test_the_publish_script_gets_the_version_the_key_and_the_approver_token() -> None:
    template = (SOURCE / "v2" / "190_publish_v2.sql").read_text(encoding="utf-8")
    out = wr.publish_script(template, workflow_key="onboarding_v2", version=DRAFT)
    assert wr.DEV_APPROVER not in out
    assert wr.APPROVER_TOKEN in out
    assert wr.version_numbers(out) == {DRAFT}


def test_a_release_for_a_version_the_script_does_not_build_is_refused(tmp_path: Path) -> None:
    (tmp_path / "versions").mkdir()
    with pytest.raises(ValueError, match="builds version"):
        wr.generate(
            workflow_key="onboarding_v2",
            version=DRAFT + 1,
            name="onboarding_v2_3",
            migrations_dir=tmp_path,
            down_revision="RULE_0001",
        )
    assert not (tmp_path / "releases").exists()


def test_a_release_names_are_checked_and_an_existing_folder_is_never_overwritten(
    tmp_path: Path,
) -> None:
    (tmp_path / "versions").mkdir()
    folder, revision_file = wr.generate(
        workflow_key="onboarding_v2",
        version=DRAFT,
        name="onboarding_v2_2",
        migrations_dir=tmp_path,
        down_revision="RULE_0001",
    )
    assert revision_file.name == "WFR_0001_release_onboarding_v2_2.py"
    assert (folder / "190_publish.sql").exists()
    assert not {p.name for p in folder.glob("*.sql")} & wr.SKIPPED_SCRIPTS
    for script in folder.glob("*.sql"):  # nothing names the dev approver or a test user
        body = script.read_text(encoding="utf-8")
        assert wr.DEV_APPROVER not in body, script.name
        assert "0002-0000000001" not in body, script.name
    text = revision_file.read_text(encoding="utf-8")
    assert 'down_revision = "RULE_0001"' in text and "_REPLACES = None" in text
    with pytest.raises(FileExistsError):
        wr.generate(
            workflow_key="onboarding_v2",
            version=DRAFT,
            name="onboarding_v2_2",
            migrations_dir=tmp_path,
            down_revision="RULE_0001",
        )
    with pytest.raises(ValueError, match="lower-case"):
        wr.generate(
            workflow_key="Bad Key",
            version=DRAFT,
            name="x",
            migrations_dir=tmp_path,
            down_revision="x",
        )
    with pytest.raises(ValueError, match="older version"):
        wr.generate(
            workflow_key="onboarding_v2",
            version=DRAFT,
            name="onboarding_v2_9",
            replaces=DRAFT,
            migrations_dir=tmp_path,
            down_revision="x",
        )


def test_a_statement_not_limited_to_what_the_release_owns_is_refused_unless_allowed(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns("__pycache__"))
    with (source / "040_data_fields.sql").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write("\nUPDATE config.data_field SET inherit = true;\n")
    (tmp_path / "versions").mkdir()
    with pytest.raises(ValueError, match="allow-updates"):
        wr.generate(
            workflow_key="onboarding_v2",
            version=DRAFT,
            name="onboarding_v2_2",
            source=source,
            migrations_dir=tmp_path,
            down_revision="RULE_0001",
        )
    assert not (tmp_path / "releases").exists()  # nothing is written when a script is refused
    _, revision_file = wr.generate(
        workflow_key="onboarding_v2",
        version=DRAFT,
        name="onboarding_v2_2",
        source=source,
        migrations_dir=tmp_path,
        down_revision="RULE_0001",
        allow_updates=True,
    )
    assert "NOT limited to rows this release owns" in revision_file.read_text(encoding="utf-8")


def test_the_real_scripts_only_rewrite_rows_the_release_owns(tmp_path: Path) -> None:
    (tmp_path / "versions").mkdir()
    _, revision_file = wr.generate(
        workflow_key="onboarding_v2",
        version=DRAFT,
        name="onboarding_v2_2",
        migrations_dir=tmp_path,
        down_revision="RULE_0001",
    )  # no allow_updates: every UPDATE/DELETE is limited
    assert "NOT limited" not in revision_file.read_text(encoding="utf-8")


def test_the_scope_of_a_rewrite_is_its_own_version_or_rows_as_seeded() -> None:
    assert wr.rewrite_scope("DELETE FROM config.t WHERE v.version_no = 2")[1]
    assert wr.rewrite_scope("DELETE FROM config.t WHERE v.status = 'draft'")[1] is None
    assert wr.rewrite_scope(f"UPDATE config.t SET a = 1 WHERE updated_by = '{wr.SYSTEM_USER}'")[1]
    assert wr.rewrite_scope("UPDATE config.t SET a = 1") == ("UPDATE config.t", None)


def test_rewrites_finds_update_delete_and_truncate_outside_strings_and_comments() -> None:
    sql = (
        "-- UPDATE in a comment\n"
        "INSERT INTO t (v) VALUES ('DELETE FROM x');\n"
        "UPDATE t SET v = 1;\n"
        "DELETE FROM t WHERE v = 2;\n"
        "TRUNCATE t;\n"
    )
    found = wr.rewrites(sql)
    assert len(found) == 3
    assert wr.rewrites("INSERT INTO t (v) VALUES ('UPDATE');") == []


@pytest.mark.parametrize(
    "sql",
    [
        "DO $$ BEGIN PERFORM 1; END $$;",
        "SELECT $tag$a;b$tag$;",
        "SELECT 1; /* a; comment */",
    ],
)
def test_syntax_the_statement_splitter_cannot_read_is_refused(sql: str) -> None:
    assert wr.unsupported_syntax(sql)


def test_dollar_signs_and_block_comments_inside_strings_or_line_comments_are_fine() -> None:
    assert not wr.unsupported_syntax("INSERT INTO t VALUES ('$$ /* x */');\n-- $$ and /* here\n")
