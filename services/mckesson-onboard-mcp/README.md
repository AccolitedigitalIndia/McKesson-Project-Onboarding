# onboard-mcp

MCP server that gives Claude (through the Cowork plugin) a small, constrained set of rule tools. Python, FastAPI, MCP SDK. Protocol: MCP streamable HTTP, JSON-RPC 2.0 over `POST /mcp`, stateless. Port **8005**.

```
Cowork plugin -> onboard-mcp (POST /mcp) -> rule service (onboard-rules, :8006)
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

Environment first (the server reads real environment variables; `.env.local` lists them all):

```
export ENVIRONMENT=local                      # unset counts as production
export ONBOARD_MCP_SERVICE_KEY=<the "onboard-mcp" key from onboard-rules' ONBOARD_RULES_TOKENS>
export ONBOARD_MCP_CLIENT_TOKEN=<24+ chars>   # optional locally; clients present it as a bearer token
export ONBOARD_MCP_DEFAULT_ACTOR=<your onboard.user uid>   # local only
```

```
# 1. rule service (needs DATABASE_URL and ONBOARD_RULES_TOKENS, see services/mckesson-onboard-rules)
cd services/mckesson-onboard-rules && poetry install --no-root
poetry run uvicorn onboard_rules.main:app --app-dir src --port 8006

# 2. this server
cd services/mckesson-onboard-mcp && poetry install --no-root
poetry run uvicorn onboard_mcp.main:app --reload --app-dir src --port 8005   # or: pnpm dev
```

`GET /health` (public) reports 503 while the rule service is unreachable. Test: `poetry run pytest`.
Docker: build from the repo root: `docker build -f services/mckesson-onboard-mcp/Dockerfile -t mckesson/onboard-mcp:local .`

## Call it by hand

```
curl -s http://localhost:8005/mcp -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -H "Authorization: Bearer $ONBOARD_MCP_CLIENT_TOKEN" -H "X-Actor-Uid: <user uid>" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'

curl -s http://localhost:8005/mcp -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -H "Authorization: Bearer $ONBOARD_MCP_CLIENT_TOKEN" -H "X-Actor-Uid: <user uid>" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"list_rules","arguments":{"query":"path"}}}'
```

## Plugin connection

Point the plugin's `.mcp.json` at the running server. `X-Actor-Uid` is the user (`onboard.user` uid)
the changes are made as; there is no role header any more:

```json
{ "mcpServers": { "onboard": { "type": "http", "url": "http://localhost:8005/mcp",
  "headers": { "Authorization": "Bearer <client token>", "X-Actor-Uid": "<user uid>" } } } }
```

## Environment

| Variable | Meaning |
| --- | --- |
| `ENVIRONMENT` | `local` relaxes the checks below. **Unset counts as production** |
| `ONBOARD_MCP_RULE_SERVICE_URL`, `ONBOARD_MCP_CATALOG_SERVICE_URL`, `ONBOARD_MCP_TIMEOUT` | Downstream services (the catalog defaults to the rule service) |
| `ONBOARD_MCP_SERVICE_KEY` | This server's own key for onboard-rules (`X-Service-Token`), 24+ characters. Required outside local; unset (local) means no call is made. Fails closed |
| `ONBOARD_MCP_CATALOG_SERVICE_KEY` | Only for a catalog service that is not the rule service |
| `ONBOARD_MCP_CLIENT_TOKENS` | **Deployed:** a JSON object, one credential per person: `{"<24+ char credential>": "<that person's onboard.user uid>"}`. The server takes the actor from the credential and ignores any `X-Actor-Uid`, so holding a credential never lets you act as someone else; remove an entry to revoke a person. **The server will not start without it outside local** |
| `ONBOARD_MCP_CLIENT_TOKEN` | LOCAL ONLY (refused elsewhere): one shared secret for every client, 24+ characters. The actor then comes from `X-Actor-Uid`. Unset locally turns the check off |
| `ONBOARD_MCP_DEFAULT_ACTOR` | LOCAL ONLY (refused elsewhere): a user uid used when a caller sends no `X-Actor-Uid`, and the identity of the stdio transport |
| `ONBOARD_MCP_ALLOWED_HOSTS` | Extra `Host` values accepted when deployed (DNS-rebinding protection) |

`ONBOARD_MCP_ENGINE_PATH` and `ONBOARD_MCP_DEFAULT_ROLE` no longer exist.

## Identity and security

- **Client authentication:** every request except `/health` needs `Authorization: Bearer <credential>`, compared in constant time (401 otherwise). Deployed, each credential in `ONBOARD_MCP_CLIENT_TOKENS` belongs to one person and fixes the actor: `X-Actor-Uid` is ignored, so a leaked credential exposes one person, not everyone. The credentials are still issued by hand (not an identity provider): replace them with a validated IdP token when it exists. The local shared secret `ONBOARD_MCP_CLIENT_TOKEN` proves only "an allowed client" and is refused outside local.
- **Service key:** this server calls onboard-rules with its own key (`X-Service-Token`, one key per calling service on the rule service's side) and never forwards a client-supplied role. The rule service reads the named user's permissions from the database on every call, and only the staff BFF's key can approve or reject: nothing reachable through this server can.
- **Size limits:** request bodies over 1 MB are a 413; tool arguments are checked before any call (rule file 200,000 bytes, facts 50,000 bytes as JSON, note/reason 4,000, ids/queries 200) and refused with a message saying which one is too large. Rule ids may contain only `a-z`, `0-9` and `-` (they go into a URL path).
- **Rule-engine tools** (`list_runnable_rules`, `explain_rule`, `evaluate_*`, `verify_*`) run the engine in `rule-engine/`, which is not an installable package. They are registered only with `ENVIRONMENT=local` and only when that folder exists in the checkout (a fixed path; no environment variable can put a directory on `sys.path`). Deployed images do not offer them.
- **Host check:** the SDK rejects unknown `Host` headers. When deployed under another hostname, add it to `ONBOARD_MCP_ALLOWED_HOSTS`.
- Logging follows ADR-0005 (`mckesson_logging`); every response carries `x-request-id`. Outbound calls are logged with `duration_ms`, never a body, key or token.

## Layout

`tools.py` the eight tools (no SDK). `server.py` registers them with the SDK; the descriptions there are what Claude reads. `clients.py` internal HTTP. `context.py` client authentication, body limit and caller identity. `main.py` FastAPI app.

## Not done yet

`poetry.lock` (regenerate after the dependency change); per-user authentication in place of the shared bearer secret; making `rule-engine/` an installable package so the engine tools can run deployed; a separate fact catalog service (set `ONBOARD_MCP_CATALOG_SERVICE_URL` when it exists).
