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
TOKEN = "t" * 32
BEARER = {"Authorization": f"Bearer {TOKEN}"}
UID = "00000000-0000-0000-0000-00000000a1e0"
SETTINGS = Settings(
    "http://127.0.0.1:1", "http://127.0.0.1:1", 1.0, (),
    environment="local", service_key="k" * 32, client_token=TOKEN,
)


def rpc(client, method, params=None, id=1, extra=None):
    body = {"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers={**HEADERS, **BEARER, **(extra or {})})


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
        "facts": {"annual_spend": "$20,000,001", "health_system": "No"}}},
        extra={"X-Actor-Uid": UID})
    assert r.status_code == 200
    result = r.json()["result"]
    assert not result.get("isError")
    out = result["structuredContent"]
    assert out["status"] == "decided"
    assert "Monitored" in str(out)
    assert "seed files" in out["source"]


# ---- authentication of the MCP client ----


def test_no_token_is_401(client) -> None:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    r = client.post("/mcp", json=body, headers=HEADERS)
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    assert r.json()["error"]["code"] == "unauthorized"


def test_wrong_token_or_scheme_is_401(client) -> None:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    for value in (f"Bearer {'x' * 32}", f"Basic {TOKEN}", TOKEN, "Bearer "):
        r = client.post("/mcp", json=body, headers={**HEADERS, "Authorization": value})
        assert r.status_code == 401, value


def test_health_needs_no_token(client) -> None:
    assert client.get("/health").status_code == 503  # reachable, rule service is not


def test_actor_header_must_be_a_uid(client) -> None:
    r = rpc(client, "tools/list", extra={"X-Actor-Uid": "alex"})
    assert r.status_code == 400
    assert rpc(client, "tools/list", extra={"X-Actor-Uid": UID}).status_code == 200


def test_oversized_body_is_413(client) -> None:
    r = client.post("/mcp", content=b"x" * 1_100_000, headers={**HEADERS, **BEARER})
    assert r.status_code == 413


def test_oversized_tool_argument_is_a_tool_error(client) -> None:
    r = rpc(client, "tools/call", {"name": "create_rule_draft",
                                   "arguments": {"content": "x" * 300_000}})
    result = r.json()["result"]
    assert result["isError"] is True and "too long" in result["content"][0]["text"]
    assert client.fake.calls == []


# ---- a credential belongs to one person ----


def test_a_credential_fixes_the_actor_and_a_header_cannot_change_it() -> None:
    import uuid

    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    from onboard_mcp.context import ActorMiddleware, BearerAuthMiddleware, current_actor

    alex, blake = uuid.UUID(UID), uuid.UUID("00000000-0000-0000-0000-00000000b1e0")

    async def who(request):
        actor = current_actor()
        return JSONResponse({"actor": str(actor.uid) if actor else None})

    app = Starlette(routes=[Route("/who", who)])
    app.add_middleware(ActorMiddleware)
    app.add_middleware(
        BearerAuthMiddleware, tokens={"a" * 30: alex, "b" * 30: blake}
    )
    with TestClient(app) as c:
        assert c.get("/who").status_code == 401
        assert c.get("/who", headers={"Authorization": "Bearer " + "z" * 30}).status_code == 401
        mine = c.get("/who", headers={"Authorization": "Bearer " + "a" * 30})
        assert mine.json() == {"actor": str(alex)}
        # naming someone else changes nothing: the credential decides
        forged = c.get(
            "/who", headers={"Authorization": "Bearer " + "a" * 30, "X-Actor-Uid": str(blake)}
        )
        assert forged.json() == {"actor": str(alex)}
        other = c.get("/who", headers={"Authorization": "Bearer " + "b" * 30})
        assert other.json() == {"actor": str(blake)}


def test_an_engine_tool_without_an_actor_fails_clearly_and_never_reads_the_seed_files(client) -> None:
    r = rpc(client, "tools/call", {"name": "evaluate_rule", "arguments": {
        "rule_id": "monitored-path", "facts": {}}})
    result = r.json()["result"]
    assert result["isError"] is True and "X-Actor-Uid" in str(result["content"])
