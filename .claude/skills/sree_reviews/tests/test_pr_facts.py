"""pr_facts.py on small throwaway git repos: the Alembic head rules and the missing-ref guard.

Run: python -m pytest .claude/skills/sree_reviews/tests -q   (no network, no GitHub)
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "pr_facts.py"
_VERSIONS = "packages/python/mckesson-onboard-db/migrations/versions"


def _load():
    spec = importlib.util.spec_from_file_location("pr_facts", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=repo, check=True, capture_output=True,
    )  # fmt: skip


def _revision(repo: Path, rev: str, down: str) -> None:
    folder = repo / _VERSIONS
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{rev}.py").write_text(f'revision = "{rev}"\ndown_revision = {down}\n', encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _git(tmp_path, "init", "-b", "main")
    _revision(tmp_path, "a", "None")
    _revision(tmp_path, "b", '"a"')
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "base")
    _git(tmp_path, "update-ref", "refs/remotes/origin/dev", "HEAD")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _facts(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    module = _load()
    sys.argv = ["pr_facts.py", *argv]
    code = module.main()
    return code, capsys.readouterr().out


def _pr(repo: Path, branch: str, *revisions: tuple[str, str]) -> None:
    _git(repo, "checkout", "-b", branch, "origin/dev")
    for rev, down in revisions:
        _revision(repo, rev, down)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", branch)


def test_a_single_child_of_the_head_leaves_one_head(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _pr(repo, "pr-1", ("c", '"b"'))
    code, out = _facts(capsys, "1")
    assert code == 0
    assert "after merging this PR: ['c']" in out
    assert "not dev's head" not in out


def test_a_second_child_of_an_old_revision_is_two_heads_and_a_fork(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _pr(repo, "pr-2", ("x", '"a"'))
    code, out = _facts(capsys, "2")
    assert code == 0
    assert "after merging this PR: ['b', 'x']" in out
    assert "revises a, which is not dev's head" in out


def test_a_merge_migration_with_two_parents_is_one_head_and_no_fork(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _pr(repo, "pr-3", ("x", '"a"'), ("m", '("b", "x")'))
    code, out = _facts(capsys, "3")
    assert code == 0
    assert "after merging this PR: ['m']" in out
    assert "not dev's head" not in out.replace("revises a, which is not dev's head ['b']: the PR is behind", "")
    assert out.count("which is not dev's head") <= 1  # x revises a: the only fork warning


def test_a_missing_ref_fails_instead_of_printing_empty_heads(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _facts(capsys, "404")
    assert code == 3
    assert "not fetched: pr-404" in out
    assert "heads" not in out


def test_a_missing_base_fails_too(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _pr(repo, "pr-5", ("c", '"b"'))
    code, out = _facts(capsys, "5", "--base", "origin/nope")
    assert code == 3
    assert "origin/nope" in out


def test_a_branch_ref_and_a_base_are_accepted(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _pr(repo, "feature", ("c", '"b"'))
    code, out = _facts(capsys, "feature", "--base", "origin/dev")
    assert code == 0
    assert "after merging this PR: ['c']" in out


def _validator():
    spec = importlib.util.spec_from_file_location("validate_payload", _SCRIPT.with_name("validate_payload.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_validator_accepts_a_changed_line_and_moves_any_other_into_the_body(repo: Path) -> None:
    _pr(repo, "pr-7", ("c", '"b"'))
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
    path = f"{_VERSIONS}/c.py"
    module = _validator()
    payload = {
        "commit_id": sha,
        "event": "COMMENT",
        "body": "b",
        "comments": [
            {"path": path, "line": 1, "side": "RIGHT", "body": "on a changed line"},
            {"path": path, "line": 99, "side": "RIGHT", "body": "off the diff"},
            {"path": "README.md", "line": 1, "side": "RIGHT", "body": "file not in the diff"},
        ],
    }
    problems, bad = module.check(payload, "origin/dev", "pr-7")
    assert problems == []
    assert [c["line"] for c in bad] == [99, 1]
    problems, _ = module.check({**payload, "commit_id": "abc"}, "origin/dev", "pr-7")
    assert problems and "40-character" in problems[0]
