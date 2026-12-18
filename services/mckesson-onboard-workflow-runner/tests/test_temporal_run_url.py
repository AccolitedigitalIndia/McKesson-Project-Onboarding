"""The link from the runner page to a case's run in the Temporal web UI (phase 7)."""

from app.temporal.models import run_url


def test_the_link_names_the_namespace_and_the_cases_workflow() -> None:
    assert run_url("http://temporal:8233", "default", "abc") == (
        "http://temporal:8233/namespaces/default/workflows/case-abc"
    )


def test_no_ui_configured_means_no_link() -> None:
    assert run_url("", "default", "abc") is None
