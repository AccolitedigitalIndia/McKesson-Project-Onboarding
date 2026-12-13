"""Tests for the on-disk workflow registry.

These guard the parse-at-first-use contract — a broken Markdown file on
disk should fail at first call, not at request time in production.
"""

from __future__ import annotations

import pytest
from app.workflows.registry import load_all_workflows, load_workflow


def test_load_all_workflows_parses_every_definition() -> None:
    # Session-level sanity: every Markdown file under definitions/ should
    # parse cleanly. Acts like a CI check for dev-authored workflow files.
    workflows = load_all_workflows()
    assert set(workflows.keys()) >= {"classify_archetype", "verify_customer_data"}
    for name, wf in workflows.items():
        assert wf.name, f"workflow {name!r} parsed but has no title"


def test_classify_archetype_exposes_ambiguous_exception() -> None:
    wf = load_workflow("classify_archetype")
    assert "ambiguous_archetype" in wf.exception_instructions


def test_verify_customer_data_covers_expected_exception_types() -> None:
    # B1.5 depends on this seed file shipping the full exception catalogue.
    wf = load_workflow("verify_customer_data")
    assert set(wf.exception_instructions.keys()) == {
        "missing_required_field",
        "invalid_format",
        "ambiguous_archetype",
        "cross_field_conflict",
        "data_quality_warning",
    }


def test_missing_workflow_raises_filenotfound() -> None:
    with pytest.raises(FileNotFoundError):
        load_workflow("no_such_workflow_definitely_not_on_disk")


@pytest.mark.parametrize(
    "malicious_name",
    [
        "../etc/passwd",
        "../../../../etc/passwd",
        "subdir/../../etc/passwd",
    ],
)
def test_path_traversal_raises_valueerror(malicious_name: str) -> None:
    # Guard from registry.py:load_workflow — names that resolve outside
    # the definitions/ directory must be rejected loudly before the file
    # is opened, even if the target doesn't exist. Protects B1.5 from
    # inheriting a CWE-22 if it ever accepts user- or config-derived
    # workflow names.
    #
    # A bare ".." is intentionally NOT in this list: `f"{name}.md"` turns
    # it into the legitimate filename "..md" inside the definitions dir,
    # which the guard correctly allows. The traversal cases here include
    # an explicit path separator so the resolved path escapes.
    with pytest.raises(ValueError, match="escapes definitions directory"):
        load_workflow(malicious_name)


def test_load_workflow_is_cached() -> None:
    # lru_cache (@cache) means the second call returns the SAME object.
    # Protects the cost of re-parsing from becoming per-request latency.
    first = load_workflow("classify_archetype")
    second = load_workflow("classify_archetype")
    assert first is second
