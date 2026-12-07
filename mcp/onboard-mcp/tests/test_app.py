"""The HTTP surface: JSON-RPC 2.0 over POST /mcp, through the real MCP SDK.

Needs fastapi + mcp installed (run `poetry install` first).
"""

import pytest
from fastapi.testclient import TestClient
from onboard_mcp.config import Settings
from onboard_mcp.main import create_app
from onboard_mcp.tools import OnboardTools

from .test_tools import ALEX, Fake

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
TOOLS = {"list_rules", "get_rule", "get_fact_catalog", "create_rule_draft", "update_rule_draft",
         "validate_rule", "submit_for_approval", "get_pending_approvals",
         "list_runnable_rules", "explain_rule", "evaluate_rule", "evaluate_rule_text",
         "evaluate_case_all_rules", "verify_rule", "verify_rule_text"}
SETTINGS = Settings("http://127.0.0.1:1", "http://127.0.0.1:1", 1.0, "", "author", ())


def rpc(client, method, params=None, id=1, extra=None):
    body = {"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers={**HEADERS, **(extra or {})})


@pytest.fixture
def client():
    fake = Fake({("GET", "/rules"): {"items": [{"id": "r1"}], "total": 1, "page": 1,
                                     "page_size": 20}})
    seen = []
    tools = OnboardTools(fake, Fake(), lambda: seen.append(1) or ALEX)
    # base_url sets the Host header the SDK checks (DNS-rebinding protection)
    with TestClient(create_app(SETTINGS, tools), base_url="http://localhost:8005") as c:
        c.fake = fake
        yield c


def test_initialize(client) -> None:
    r = rpc(client, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                   "clientInfo": {"name": "test", "version": "0"}})
    assert r.status_code == 200
    result = r.json()["result"]
    assert result["serverInfo"]["name"] == "onboard-mcp"
    assert "get_rule" in result["instructions"]


def test_tools_list_has_exactly_the_eight_tools(client) -> None:
    r = rpc(client, "tools/list")
    names = {t["name"] for t in r.json()["result"]["tools"]}
    assert names == TOOLS
    assert not names & {"approve_change", "reject", "delete_rule"}


def test_tools_call_runs_a_tool(client) -> None:
    r = rpc(client, "tools/call", {"name": "list_rules", "arguments": {"query": "path"}})
    result = r.json()["result"]
    assert result["isError"] is False
    assert client.fake.calls[0]["params"]["q"] == "path"


def test_tool_failure_is_reported_as_an_error_result(client) -> None:
    r = rpc(client, "tools/call", {"name": "list_rules", "arguments": {"status": "bogus"}})
    result = r.json()["result"]
    assert result["isError"] is True
    assert "status must be one of" in result["content"][0]["text"]


def test_unknown_host_is_refused(client) -> None:
    r = rpc(client, "tools/list", extra={"Host": "evil.example.com"})
    assert r.status_code in (400, 421)


def test_health_reports_unreachable_rule_service(client) -> None:
    r = client.get("/health")
    assert r.status_code == 503 and r.json()["rule_service"] == "unreachable"


def test_engine_tool_decides_a_case(client) -> None:
    # the rule service is unreachable here, so the engine falls back to the seed rules and says so
    r = rpc(client, "tools/call", {"name": "evaluate_rule", "arguments": {
        "rule_id": "monitored-path",
        "facts": {"annual_spend": "$20,000,001", "health_system": "No"}}})
    assert r.status_code == 200
    result = r.json()["result"]
    assert not result.get("isError")
    out = result["structuredContent"]
    assert out["status"] == "decided"
    assert "Monitored" in str(out)
    assert "seed files" in out["source"]
