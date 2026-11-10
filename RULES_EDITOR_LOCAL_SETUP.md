# Rules editor: run and integrate it locally

How to start the rules-editor stack on your machine, connect a client (Cowork, Claude Code, or plain HTTP), try it
end to end, run the tests, and fix the usual problems. Commands are PowerShell, run from the repo root unless a
`cd` says otherwise.

## 1. What you are starting

```
Business user (alex = author, riley = reviewer)
      │ chat
      ▼
Claude (Cowork or Claude Code)  ◄── plugin skill: how to talk and how to write a rule
      │ 8 tools
      ▼
onboard-mcp          http://127.0.0.1:8005/mcp    gateway: no database, forwards who you are
      │ HTTP + X-Actor / X-Actor-Role headers
      ▼
onboard-rules        http://127.0.0.1:8004        the rule service
   ├─ rule_schema    packages/python/rule-schema  parser, writer, models (WI-5)
   ├─ validators     onboard_rules/validators     syntax, completeness, conflicts, quality (WI-6)
   ├─ catalog        onboard_rules/domain/catalog facts and outcomes a rule may use (YAML)
   └─ workflow       draft → submitted → approved/rejected, versions, audit log
      │
      ▼
SQLite file          services/onboard-rules/onboard_rules.db   (created on first start)
```

Two processes to run (the rule service and the MCP server), plus one client. This stack is the rule **editor**: it
writes, checks, approves and versions rules. Approved rules are stored; the engine that *executes* them against a
customer case (the decision service and rule engine, WI-13 and WI-14) is not built yet.

## 2. Prerequisites

- Git, Python 3.11 or newer, and [Poetry](https://python-poetry.org/) on your PATH.
- Windows: if `python` opens the Microsoft Store, use `py`, or put your real Python first on `PATH` for the session:
  `$env:Path = "$env:LOCALAPPDATA\Programs\Python\Python312;$env:LOCALAPPDATA\Programs\Python\Python312\Scripts;" + $env:Path`
- Not needed: Node, pnpm, Docker or PostgreSQL (the rule service falls back to SQLite).

## 3. Get the code

```powershell
git fetch origin
git checkout feature/format-switch      # same code as the remote branch demo1
git pull
```

## 4. Install (first time only)

```powershell
cd services\onboard-rules; poetry install; cd ..\..
cd mcp\onboard-mcp;        poetry install; cd ..\..
cd packages\python\rule-schema; poetry install; cd ..\..\..
```

`rule-schema` is not installed as a package: the rule service finds it through a small path bootstrap in
`onboard_rules/__init__.py`, so `poetry install` in the service folder is enough to run it.

## 5. Start the rule service (terminal 1)

```powershell
cd services\onboard-rules
poetry run uvicorn onboard_rules.main:app --app-dir src --port 8004
```

(`pnpm dev:rule-api` in that folder runs the same command with `--reload`.) On first start it creates
`services\onboard-rules\onboard_rules.db` and loads 14 sample rules and lists.

Check it: open <http://127.0.0.1:8004/docs> (interactive API) or <http://127.0.0.1:8004/rules?page_size=1>,
which shows `"total":14`. `http://127.0.0.1:8004/` itself returns 404; that is normal, the service has no home page.

## 6. Start the MCP server (terminal 2)

```powershell
cd mcp\onboard-mcp
poetry run uvicorn onboard_mcp.main:app --app-dir src --port 8005
```

Check it: a browser request to <http://127.0.0.1:8005/mcp> answers `406 Not Acceptable`. That means it is up (an MCP
client sends different headers).

## 7. Connect a client

The user's identity is just two headers on every request: `X-Actor` and `X-Actor-Role`
(`alex` / `author`, `riley` / `reviewer`). This is a placeholder for real login.

### A. Cowork (the plugin)

```powershell
python plugins\rule-editor\build_plugin.py --user alex
python plugins\rule-editor\build_plugin.py --user riley
```

The zips are written to `plugins\rule-editor\dist\`. In Cowork: remove every rule-editor plugin, quit and reopen
Cowork, then Customize → Plugins → Upload plugin and choose **one** zip. Start a **new chat**.

- **Switch user:** remove the plugin, upload the other zip, new chat. Install only one at a time; the two zips share a name.
- **Always rebuild after pulling.** An old zip still teaches the old plain-English format, which the service refuses.
- **Tools do not appear?** Cowork's sandbox may not reach `localhost:8005`. Build the zip with
  `--mcp-url http://<address Cowork can reach>:8005/mcp` and start the MCP server with
  `$env:ONBOARD_MCP_ALLOWED_HOSTS="<that host>:8005"`.

### B. Claude Code (an alternative to Cowork; not run by the authors of this guide)

Create `.mcp.json` in the repo root, one server per user, and approve the project servers when Claude Code asks:

```json
{
  "mcpServers": {
    "onboard-alex": {
      "type": "http",
      "url": "http://127.0.0.1:8005/mcp",
      "headers": { "X-Actor": "alex", "X-Actor-Role": "author" }
    },
    "onboard-riley": {
      "type": "http",
      "url": "http://127.0.0.1:8005/mcp",
      "headers": { "X-Actor": "riley", "X-Actor-Role": "reviewer" }
    }
  }
}
```

Give Claude the skill: load `plugins/rule-editor` as a local plugin if your version supports it, otherwise copy
`plugins/rule-editor/skills/rule-editing/SKILL.md` to `.claude/skills/rule-editing/SKILL.md`. Then say which user you
mean ("using the onboard-alex tools, ..."). Tell it to use only the onboard tools, not file edits.

### C. No Claude at all

Open <http://127.0.0.1:8004/docs> and send requests with the headers above. This is the quickest way to check the
service on its own.

## 8. Try it

As alex:

1. "What does the monitored path rule do?" A plain-English answer; no draft is created.
2. "Lower the monitored path threshold from $20M to $15M." Claude restates it and asks for examples. Reply: "Yes.
   $15,000,001 goes monitored; exactly $15,000,000 stays automated; $14,999,999 stays automated; a small health
   system at $5,000,000 is monitored; a small clinic at $2,000,000 is automated." It saves a draft and the checks pass.
3. "Write a new rule: ask customers in Ohio for a copy of their license." Reply with examples: Ohio asked, Texas not,
   Florida not, nothing entered not.
4. "Also send any customer with more than 3 locations to the monitored path." Refused: the catalog has no such fact.
5. "Submit the threshold change. Reason: Sales Ops agreed a lower line."

As riley: "What's waiting for me to review?" Claude lists it and explains it, but cannot approve; approval happens
outside the chat. Approve:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8004/rules/monitored-path/approve -Headers @{"X-Actor"="riley";"X-Actor-Role"="reviewer"} -ContentType "application/json" -Body '{"effective_date":"2026-12-15","comment":"ok"}'
```

or reject with a reason (the author then sees it in chat):

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8004/rules/monitored-path/reject -Headers @{"X-Actor"="riley";"X-Actor-Role"="reviewer"} -ContentType "application/json" -Body '{"reason":"Please add an example at $15,000,000"}'
```

Look at the result in the browser:

- <http://127.0.0.1:8004/rules/monitored-path> shows the current text, version and effective date.
- `.../rules/monitored-path/versions` lists approved versions (never edited).
- `.../rules/monitored-path/audit` shows who did what and when. It is listed **oldest first**; the newest entry is at the bottom.
- <http://127.0.0.1:8004/catalog> shows every fact and outcome a rule may use.

## 9. Configuration and database

| Setting | Where | Default |
| --- | --- | --- |
| `ONBOARD_RULES_DATABASE_URL` (or `DATABASE_URL`) | rule service | SQLite file `services/onboard-rules/onboard_rules.db` |
| `ONBOARD_RULES_SEED_ON_START` | rule service | `true`: load the 14 samples when the database is empty |
| `.env` in `services/onboard-rules/` | rule service | optional; real environment variables win |
| `ONBOARD_MCP_RULE_SERVICE_URL` | MCP server | `http://127.0.0.1:8004` |
| `ONBOARD_MCP_CATALOG_SERVICE_URL` | MCP server | same as the rule service |
| `ONBOARD_MCP_ALLOWED_HOSTS` | MCP server | none; extra `Host` values to accept |
| `ONBOARD_MCP_DEFAULT_ACTOR` / `_ROLE` | MCP server | none / `author`; used only when a caller sends no `X-Actor` |
| `ONBOARD_MCP_TIMEOUT` | MCP server | `10` seconds |

Ports: rule service **8004**, MCP server **8005**. (Port 8003 belongs to the separate PostgreSQL-based rules store in
`services/onboard-rules/src/app`, which is not used by this stack.)

### The database

**What the stack uses.** The rule service stores everything in one SQLite file,
`services\onboard-rules\onboard_rules.db`, wherever you start it from. It is created on first start and needs no setup.
Four tables (defined in `onboard_rules/models.py`):

| Table | Holds |
| --- | --- |
| `rules` | each rule's current text, status (`draft`, `submitted`, `approved`, `rejected`), kind and creator |
| `rule_versions` | every approved version (text, effective date, author, approver); rows are only ever added |
| `rule_drafts` | the open draft of a rule, with the submit reason and the reviewer's comment |
| `rule_audit_log` | who did what and when, per rule |

**Look inside it.** The browser URLs in section 8 show the same data. To query the file directly (from
`services\onboard-rules`):

```powershell
poetry run python -c "import sqlite3; c=sqlite3.connect('onboard_rules.db'); print(c.execute('select id, status, kind from rules').fetchall())"
```

or open the file in a SQLite viewer such as DB Browser for SQLite. Reset it by deleting the file (section 12).

**Point the rule service at PostgreSQL (optional).** Set a URL before starting the service:

```powershell
$env:ONBOARD_RULES_DATABASE_URL="postgresql://user:password@localhost:5432/mydb"
```

The service connects, but it creates **its own four tables above** in the database's default schema (no migrations).
It does **not** use the PostgreSQL rules store in `src/app`. Do not point it at a shared database that other services use.

**Watch out for `DATABASE_URL`.** The rule service reads `ONBOARD_RULES_DATABASE_URL`, and if that is not set it falls
back to `DATABASE_URL`, including a `DATABASE_URL` line in `services\onboard-rules\.env`. So:

- Do **not** copy `services\onboard-rules\.env.example` to `.env` for this stack: it contains a `DATABASE_URL` for the
  PostgreSQL store, and the rule service would silently start using that database.
- If you set `$env:DATABASE_URL` to run `alembic` (below), use a different terminal for the rule service, or clear it
  first with `Remove-Item Env:DATABASE_URL`.

**The separate PostgreSQL rules store (not used by this stack).** `services/onboard-rules/src/app` and `alembic/` hold
the intended PostgreSQL design: six tables (`rules`, `rule_versions`, `rule_drafts`, `rule_audit_log`, `approvals`,
`approval_decisions`) in a schema called `rules_editor`. To create them locally (needs Docker):

```powershell
cd services\onboard-rules
docker compose up -d db          # PostgreSQL 16 on 127.0.0.1:5434, user/password onboard, database onboard_rules
$env:DATABASE_URL="postgresql://onboard:onboard@localhost:5434/onboard_rules"
poetry run alembic upgrade head  # creates the six tables in the rules_editor schema
poetry run alembic check         # models and migration agree
Remove-Item Env:DATABASE_URL     # so the rule service does not pick it up
```

Inspect them with any PostgreSQL client, for example `psql -h localhost -p 5434 -U onboard -d onboard_rules -c "\dt rules_editor.*"`.
That store's app (`poetry run uvicorn app.main:app --app-dir src --port 8003`) has only `/health` and `/livez` so far; the
rule editor does not read or write these tables yet. Moving the service onto them is planned, not done.

## 10. Run the tests

```powershell
cd packages\python\rule-schema; poetry run pytest -q          # the parser and grammar
cd services\onboard-rules;      poetry run pytest -q          # service, validators, seeds (PostgreSQL tests skip)
cd mcp\onboard-mcp;             poetry run pytest -q          # the MCP tools
```

Lint and types (what CI runs): in `services/onboard-rules` and `packages/python/rule-schema`, `poetry run ruff check .`,
`poetry run ruff format --check .` and `poetry run mypy src tests` (the service also needs `alembic`).

PostgreSQL integration tests (optional) need a throwaway database whose name ends in `_test`; the tests wipe it.
For example `docker compose up -d db` in `services/onboard-rules`, then:

```powershell
$env:TEST_DATABASE_URL="postgresql://onboard:onboard@localhost:5434/onboard_rules_test"; $env:REQUIRE_INTEGRATION_DB="1"
cd services\onboard-rules; poetry run pytest -q
```

## 11. Where things are

| Path | What |
| --- | --- |
| `packages/python/rule-schema/` | the rule format: `GRAMMAR.md`, parser, writer, models, 11 sample rules in `tests/samples` |
| `services/onboard-rules/src/onboard_rules/` | the rule service: `service.py` (workflow), `routers/`, `validators/`, `domain/catalog*`, `seed/` |
| `services/onboard-rules/src/app/`, `alembic/` | the separate PostgreSQL rules store (migrations, models); not wired into this stack |
| `mcp/onboard-mcp/` | the MCP server and its 8 tools |
| `plugins/rule-editor/` | the Cowork/Claude plugin: skill, commands, `build_plugin.py` |

Writing a rule: the exact format is in `packages/python/rule-schema/GRAMMAR.md`. The catalog is two YAML files in
`services/onboard-rules/src/onboard_rules/domain/catalog/`; adding a fact means a developer edits them.

## 12. Stop and reset

Press Ctrl+C in each terminal. To reset all rules and drafts: stop the rule service, delete
`services\onboard-rules\onboard_rules.db`, start it again (it reloads the 14 samples).

## 13. Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `No module named 'rule_schema'` when starting the service | Start it from `services\onboard-rules` with `--app-dir src` (as above) on the `feature/format-switch` code or newer. |
| `404 Not Found` for `GET /` | Normal. Use `/docs` or `/rules`. |
| `python` opens the Microsoft Store | Use `py`, or fix `PATH` (section 2). |
| Port already in use | Another copy is running. Stop it, or pass a different `--port` (then set `ONBOARD_MCP_RULE_SERVICE_URL`). |
| Cowork shows the wrong user | Remove all rule-editor plugins, quit and reopen Cowork, upload one zip, new chat. Check the **last** audit entry. |
| "This draft belongs to riley" | A draft belongs to its author. Discard it as that user (`DELETE /rules/<id>`) or reset the database. |
| Claude's rule is refused with a line number | The step is not in the rule format. Claude should fix it and retry. If it keeps writing plain English, the plugin zip is old: rebuild and reinstall it. |
| Old rules fail to read | A SQLite file from before the format change holds old plain-English rules. Delete it (section 12). |
| Rules vanish or the service errors about PostgreSQL | The rule service picked up a `DATABASE_URL` (from your shell or a `.env` copied from `.env.example`) and is using PostgreSQL. Remove it (`Remove-Item Env:DATABASE_URL`, delete `.env`) and restart. |
| Tools missing in Cowork | Cowork cannot reach `localhost:8005`: see the `--mcp-url` note in section 7A. |
| Rule saves as a draft but cannot be submitted | The checks found an error (unknown fact, clashing rule, bad value). Read the message; fix; save again. |

## 14. Known limits

- The stack edits, checks, approves and versions rules; it does not execute them. The decision service and rule engine
  (WI-13, WI-14) are not built, and a rule's examples are stored but not yet run against its steps (WI-7).
- Storage is the service's own SQLite tables, not the PostgreSQL tables in `src/app`.
- The fact catalog is a local YAML file, not a separate service (WI-11).
- Identity is a header, not a login.
- The Docker image and the CI pipeline for this stack are configured but have not been run end to end.
