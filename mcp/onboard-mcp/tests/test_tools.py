"""Tool logic against a fake backend. No network, no MCP SDK."""

import asyncio
from typing import Any

from onboard_mcp.context import Actor
from onboard_mcp.errors import BackendError, BackendUnavailable, ToolFailure
from onboard_mcp.tools import OnboardTools

ALEX = Actor("alex", "author")
OK = {"valid": True, "errors": [], "warnings": [], "checks_run": ["x"]}


class Fake:
    """Records calls; answers from a {(method, path): response} table."""

    def __init__(self, answers: dict[tuple[str, str], Any] | None = None):
        self.answers, self.calls = answers or {}, []

    async def request(self, method, path, *, params=None, body=None, actor=None):
        self.calls.append({"method": method, "path": path, "params": params, "body": body,
                           "actor": actor})
        answer = self.answers[(method, path)]
        if isinstance(answer, Exception):
            raise answer
        return answer


def tools(answers=None, actor=ALEX, catalog=None):
    rules = Fake(answers)
    return OnboardTools(rules, catalog or Fake(), lambda: actor), rules


def run(coro):
    return asyncio.run(coro)


def fails(coro) -> str:
    try:
        asyncio.run(coro)
    except ToolFailure as e:
        return str(e)
    raise AssertionError("expected ToolFailure")


def test_list_rules_passes_filters_and_actor() -> None:
    t, rules = tools({("GET", "/rules"): {"items": [], "total": 0, "page": 1, "page_size": 20}})
    run(t.list_rules(query="path", status="approved"))
    call = rules.calls[0]
    assert call["params"] == {"q": "path", "status": "approved", "page": 1, "page_size": 20}
    assert call["actor"] == ALEX


def test_list_rules_rejects_bad_status_and_paging() -> None:
    t, rules = tools()
    assert "status must be one of" in fails(t.list_rules(status="done"))
    assert "page_size" in fails(t.list_rules(page_size=500))
    assert rules.calls == []


def test_get_rule_by_id_and_by_version() -> None:
    versions = [{"version_num": 2, "content": "v2"}, {"version_num": 1, "content": "v1"}]
    t, rules = tools({("GET", "/rules/r1"): {"id": "r1", "content": "now"},
                      ("GET", "/rules/r1/versions"): versions})
    assert run(t.get_rule("r1"))["content"] == "now"
    assert run(t.get_rule("r1", version=1)) == {"id": "r1", "version_num": 1, "content": "v1"}
    assert "Approved versions: 2, 1" in fails(t.get_rule("r1", version=9))


def test_get_rule_requires_id() -> None:
    t, _ = tools()
    assert "'rule_id' is required" in fails(t.get_rule(" "))


def test_fact_catalog_filters_by_kind_and_search() -> None:
    cat = {"facts": [{"name": "annual_spend", "label": "Annual spend", "aliases": ["yearly"]},
                     {"name": "health_system", "label": "Health system"}],
           "outcomes": [{"name": "path", "label": "Path"}]}
    t, _ = tools(catalog=Fake({("GET", "/catalog"): cat}))
    assert [f["name"] for f in run(t.get_fact_catalog(search="YEARLY"))["facts"]] == [
        "annual_spend"]
    only = run(t.get_fact_catalog(kind="outcomes"))
    assert list(only) == ["outcomes"] and only["outcomes"][0]["name"] == "path"
    assert "kind must be one of" in fails(t.get_fact_catalog(kind="bogus"))


def test_create_draft_sends_content_and_returns_validation() -> None:
    saved = {"rule": {"id": "r1", "name": "R1", "status": "draft", "content": "big",
                      "current_version": None},
             "validation": {"valid": False, "errors": [{"message": "bad"}], "warnings": []}}
    t, rules = tools({("POST", "/rules"): saved})
    out = run(t.create_rule_draft("text"))
    assert rules.calls[0]["body"] == {"content": "text"} and rules.calls[0]["actor"] == ALEX
    assert out["rule"] == {"id": "r1", "name": "R1", "status": "draft", "current_version": None}
    assert out["valid"] is False and out["errors"] == [{"message": "bad"}]
    assert "content" not in out["rule"]  # not echoed back at Claude


def test_writes_need_an_identity() -> None:
    t, rules = tools(actor=None)
    assert "X-Actor" in fails(t.create_rule_draft("text"))
    assert "X-Actor" in fails(t.update_rule_draft("r1", "text"))
    assert "X-Actor" in fails(t.submit_for_approval("r1", "why"))
    assert rules.calls == []


def test_update_draft_sends_note() -> None:
    saved = {"rule": {"id": "r1", "status": "draft"}, "validation": OK}
    t, rules = tools({("PUT", "/rules/r1"): saved})
    run(t.update_rule_draft("r1", "text", note="lower it"))
    assert rules.calls[0]["body"] == {"content": "text", "note": "lower it"}


def test_validate_runs_every_check_in_one_call() -> None:
    warn = {"severity": "warning", "message": "may overlap"}
    full = {**OK, "warnings": [warn],
            "checks_run": ["syntax", "completeness", "conflicts", "quality"]}
    t, rules = tools({("POST", "/rules/validate"): full})
    out = run(t.validate_rule("text", "r1"))
    assert out == full
    assert [c["path"] for c in rules.calls] == ["/rules/validate"]
    assert rules.calls[0]["body"] == {"content": "text", "rule_id": "r1"}


def test_validate_says_when_the_file_could_not_be_read() -> None:
    bad = {"valid": False, "errors": [{"message": "line 18: no header"}], "warnings": [],
           "checks_run": ["syntax"]}
    t, rules = tools({("POST", "/rules/validate"): bad})
    out = run(t.validate_rule("oops"))
    assert out["valid"] is False and "skipped" in out["note"]
    assert out["errors"] == bad["errors"] and len(rules.calls) == 1


def test_validate_errors_from_any_check_make_it_invalid() -> None:
    err = {"severity": "error", "category": "completeness", "message": "not in the catalog"}
    t, _ = tools({("POST", "/rules/validate"): {
        **OK, "valid": False, "errors": [err],
        "checks_run": ["syntax", "completeness", "conflicts", "quality"]}})
    out = run(t.validate_rule("text"))
    assert out["valid"] is False and out["errors"] == [err] and "note" not in out


def test_submit_needs_reason_and_reports_backend_issues() -> None:
    t, _ = tools()
    assert "'reason' is required" in fails(t.submit_for_approval("r1", ""))
    refused = BackendError(422, "validation_failed", "Fix these errors before submitting.",
                           [{"severity": "error", "section": "Examples",
                             "message": "the rule needs at least 3 examples"}])
    t, _ = tools({("POST", "/rules/r1/submit"): refused})
    msg = fails(t.submit_for_approval("r1", "why"))
    assert "Fix these errors" in msg and "- [error] Examples: the rule needs at least 3" in msg


def test_submit_success() -> None:
    t, rules = tools({("POST", "/rules/r1/submit"): {"id": "r1", "status": "submitted"}})
    out = run(t.submit_for_approval("r1", "lower threshold"))
    assert out["rule"]["status"] == "submitted" and "reviewer" in out["message"]
    assert rules.calls[0]["body"] == {"reason": "lower threshold"}


def test_pending_approvals_asks_for_submitted_only() -> None:
    t, rules = tools({("GET", "/rules"): {"items": [], "total": 0}})
    run(t.get_pending_approvals())
    assert rules.calls[0]["params"]["status"] == "submitted"


RILEY = Actor("riley", "reviewer")


def test_approve_and_reject_are_reviewer_only() -> None:
    t, rules = tools()  # alex is an author
    assert "Only reviewers" in fails(t.approve_rule("r1", "2026-12-01"))
    assert "Only reviewers" in fails(t.reject_rule("r1", "why"))
    t, rules = tools(actor=None)
    assert "X-Actor" in fails(t.approve_rule("r1", "2026-12-01"))
    assert rules.calls == []


def test_approve_sends_date_and_comment_as_the_reviewer() -> None:
    t, rules = tools({("POST", "/rules/r1/approve"): {"id": "r1", "status": "approved"}},
                     actor=RILEY)
    out = run(t.approve_rule("r1", "2026-12-01", "ok"))
    assert out["rule"]["status"] == "approved"
    assert rules.calls[0]["body"] == {"effective_date": "2026-12-01", "comment": "ok"}
    assert rules.calls[0]["actor"] == RILEY
    assert "'effective_date' is required" in fails(t.approve_rule("r1", " "))


def test_reject_needs_reason_and_sends_it() -> None:
    t, rules = tools({("POST", "/rules/r1/reject"): {"id": "r1", "status": "rejected"}},
                     actor=RILEY)
    assert "'reason' is required" in fails(t.reject_rule("r1", ""))
    out = run(t.reject_rule("r1", "needs an example"))
    assert out["rule"]["status"] == "rejected"
    assert rules.calls[0]["body"] == {"reason": "needs an example"}


def test_unreachable_service_is_a_plain_message() -> None:
    t, _ = tools({("GET", "/rules"): BackendUnavailable("The rule service is not reachable.")})
    assert "not reachable" in fails(t.list_rules())
