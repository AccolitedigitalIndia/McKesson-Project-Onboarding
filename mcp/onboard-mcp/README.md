# onboard-mcp

MCP server that gives Claude (through the Cowork plugin) a small, constrained set of rule tools. Python, FastAPI, MCP SDK. Protocol: MCP streamable HTTP, JSON-RPC 2.0 over `POST /mcp`, stateless. Port **8005**.

```
Cowork plugin -> onboard-mcp (POST /mcp) -> rule service (onboard-rules, :8004)
                                         -> fact catalog service (GET /catalog; onboard-rules serves it for now)
```

It holds no rules and no business logic. Every tool is one or two HTTP calls to the services below it.

## Tools

| Tool | Calls | Notes |
|---|---|---|
| `list_rules` | `GET /rules` | `query`, `status`, `page`, `page_size` |
| `get_rule` | `GET /rules/{id}` (or `/versions`) | optional `version` |
| `get_fact_catalog` | `GET /catalog` | `kind` all/facts/outcomes, `search` |
| `create_rule_draft` | `POST /rules` | whole rule file; returns validation |
| `update_rule_draft` | `PUT /rules/{id}` | whole rule file plus `note` |
| `validate_rule` | `POST /rules/validate/syntax` then `/conflicts` | stops after syntax errors |
| `submit_for_approval` | `POST /rules/{id}/submit` | needs a `reason` |
| `get_pending_approvals` | `GET /rules?status=submitted` | the review queue |

Deliberately missing: approve, reject, delete. Those stay with human reviewers, so Claude cannot approve its own work.

## Run

```
# 1. rule service
cd services/onboard-rules && poetry install --no-root
poetry run uvicorn onboard_rules.main:app --app-dir src --port 8004

# 2. this server
cd mcp/onboard-mcp && poetry install --no-root
cp .env.example .env     # optional
poetry run uvicorn onboard_mcp.main:app --reload --app-dir src --port 8005   # or: pnpm dev
```

`GET /health` reports 503 while the rule service is unreachable. Test: `poetry run pytest`.

## Call it by hand

```
curl -s http://localhost:8005/mcp -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" -H "X-Actor: alex" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'

curl -s http://localhost:8005/mcp -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" -H "X-Actor: alex" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"list_rules","arguments":{"query":"path"}}}'
```

## Plugin connection

Point the plugin's `.mcp.json` at the running server. `X-Actor` is who the changes are made as:

```json
{ "mcpServers": { "onboard": { "type": "http", "url": "http://localhost:8005/mcp",
  "headers": { "X-Actor": "alex", "X-Actor-Role": "author" } } } }
```

## Identity and security

- **Placeholder auth:** the caller's `X-Actor` / `X-Actor-Role` headers are forwarded to the rule service, which enforces "only the author edits" and "nobody reviews their own change". For local dev set `ONBOARD_MCP_DEFAULT_ACTOR`. Real auth plugs in at `context.py`.
- **Host check:** the SDK rejects unknown `Host` headers (DNS-rebinding protection). When deployed under another hostname, add it to `ONBOARD_MCP_ALLOWED_HOSTS`.

## Layout

`tools.py` the eight tools (no SDK). `server.py` registers them with the SDK; the descriptions there are what Claude reads. `clients.py` internal HTTP. `context.py` caller identity. `main.py` FastAPI app.

## Not done yet

`poetry.lock`; real auth; a separate fact catalog service (set `ONBOARD_MCP_CATALOG_SERVICE_URL` when it exists).
