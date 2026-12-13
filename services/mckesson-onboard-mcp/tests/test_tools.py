"""Tool logic against a fake backend. No network, no MCP SDK."""

import asyncio
import uuid
from typing import Any

from onboard_mcp.context import Actor
from onboard_mcp.errors import BackendError, BackendUnavailable, ToolFailure
from onboard_mcp.tools import (
    MAX_CONTENT_BYTES,
    MAX_FACTS_BYTES,
    MAX_TEXT_BYTES,
    OnboardTools,
    limit_payload,
)

ALEX = Actor(uuid.UUID("00000000-0000-0000-0000-00000000a1e0"))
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
    t, _rules = tools({("GET", "/rules/r1"): {"id": "r1", "content": "now"},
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


def test_validate_runs_syntax_then_conflicts_and_merges() -> None:
    warn = {"severity": "warning", "message": "may overlap"}
    t, rules = tools({
        ("POST", "/rules/validate/syntax"): OK,
        ("POST", "/rules/validate/conflicts"): {**OK, "warnings": [warn]}})
    out = run(t.validate_rule("text", "r1"))
    assert out["valid"] is True and out["warnings"] == [warn]
    assert out["checks_run"] == ["syntax", "conflicts"]
    assert [c["path"] for c in rules.calls] == ["/rules/validate/syntax",
                                                "/rules/validate/conflicts"]
    assert rules.calls[0]["body"] == {"content": "text", "rule_id": "r1"}


def test_validate_stops_after_syntax_errors() -> None:
    bad = {"valid": False, "errors": [{"message": "no header"}], "warnings": [],
           "checks_run": ["syntax"]}
    t, rules = tools({("POST", "/rules/validate/syntax"): bad})
    out = run(t.validate_rule("oops"))
    assert out["valid"] is False and "skipped" in out["note"]
    assert len(rules.calls) == 1


def test_validate_conflict_errors_make_it_invalid() -> None:
    err = {"severity": "error", "message": "same inputs"}
    t, _ = tools({("POST", "/rules/validate/syntax"): OK,
                  ("POST", "/rules/validate/conflicts"): {**OK, "valid": False, "errors": [err]}})
    out = run(t.validate_rule("text"))
    assert out["valid"] is False and out["errors"] == [err]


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


def test_unreachable_service_is_a_plain_message() -> None:
    t, _ = tools({("GET", "/rules"): BackendUnavailable("The rule service is not reachable.")})
    assert "not reachable" in fails(t.list_rules())


# ---- input size limits and id shape ----


def test_oversized_text_arguments_are_refused_before_any_call() -> None:
    t, rules = tools()
    big = "x" * (MAX_CONTENT_BYTES + 1)
    assert "'content' is too long" in fails(t.create_rule_draft(big))
    assert "'content' is too long" in fails(t.update_rule_draft("r1", big))
    assert "'content' is too long" in fails(t.validate_rule(big))
    assert "'reason' is too long" in fails(t.submit_for_approval("r1", "x" * (MAX_TEXT_BYTES + 1)))
    assert "'note' is too long" in fails(t.update_rule_draft("r1", "ok", "x" * (MAX_TEXT_BYTES + 1)))
    assert "'query' is too long" in fails(t.list_rules(query="x" * 201))
    assert "'search' is too long" in fails(t.get_fact_catalog(search="x" * 201))
    assert rules.calls == []


def test_limits_count_bytes_not_characters() -> None:
    t, _ = tools()
    two_byte = "\u00e9" * (MAX_TEXT_BYTES // 2 + 1)  # fewer characters than the limit, more bytes
    assert len(two_byte) < MAX_TEXT_BYTES
    assert "'reason' is too long" in fails(t.submit_for_approval("r1", two_byte))


def test_payload_limit_and_plain_json() -> None:
    assert limit_payload({"a": 1}, "facts") == {"a": 1}
    try:
        limit_payload({"k": "x" * (MAX_FACTS_BYTES + 1)}, "facts")
    except ToolFailure as e:
        assert "'facts' is too large" in str(e)
    else:
        raise AssertionError("expected ToolFailure")


def test_rule_id_goes_into_a_path_so_only_real_ids_pass() -> None:
    t, rules = tools()
    for bad in ("../admin", "a/b", "A", "x?y=1", "a b", "-a", "a" * 300):
        assert fails(t.get_rule(bad))
    assert rules.calls == []
