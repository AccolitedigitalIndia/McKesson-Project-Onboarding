# rule-editor plugin (Cowork)

Lets a business user change OnBoard's onboarding rules by chatting in Cowork. The plugin is a skill (agent instructions), slash commands, and a connection to the `onboard-mcp` server. It runs nothing itself.

```
Cowork -> this plugin -> onboard-mcp (services/mckesson-onboard-mcp, POST /mcp) -> onboard-rules (services/mckesson-onboard-rules) -> database
```

## Start the stack

Both services refuse to start without their environment (see `services/mckesson-onboard-rules/README.md` and
`services/mckesson-onboard-mcp/README.md`: database, service keys, client token; `ENVIRONMENT=local` for dev).

```powershell
cd services\onboard-rules; poetry install --no-root
poetry run uvicorn onboard_rules.main:app --app-dir src --port 8006     # ONBOARD_RULES_SEED_ON_START=true loads 14 sample rules (local only)

cd mcp\onboard-mcp; poetry install --no-root
poetry run uvicorn onboard_mcp.main:app --app-dir src --port 8005
```

## Build and install

1. Build a zip for the user you want to be. The user is an `onboard.user` uid; what they may do (author: `rules.edit`) comes from their permissions in the database. Reviewing (`rules.review`) is done by the staff app, never through this plugin:

   ```powershell
   $env:ONBOARD_MCP_CLIENT_TOKEN = "<the secret onboard-mcp expects>"
   python plugins\rule-editor\build_plugin.py --user-uid <uid> --label alex
   ```

   This writes `plugins/rule-editor/dist/rule-editor-alex.zip` with `.mcp.json` pointing at `http://localhost:8005/mcp` (change with `--mcp-url`), the client token as a bearer token, and the uid as the `X-Actor-Uid` header. The zip holds a secret: do not share or commit it.
2. In Claude Desktop, open **Cowork**, then **Customize → Plugins → Upload plugin** and choose the zip.
3. To switch user, build the other user's zip and install it (remove the old one).

Open question (the RE-1 spike): whether Cowork's sandbox can reach `localhost:8005` on the host. If the tools do not appear, check that first; a hostname the sandbox can reach may be needed (`--mcp-url`, and add it to `ONBOARD_MCP_ALLOWED_HOSTS` on the server).

## Commands

| Command | Use |
|---|---|
| `/start-change` | Start a change, or write a new rule |
| `/new-rule` | Write a brand-new rule as a draft |
| `/update-rule` | Save an edit to a rule that already has a draft |
| `/check-rule` | Check a rule for errors and conflicts, saving nothing |
| `/my-changes` | Rules with work in progress and where each stands |
| `/continue-change` | Pick up where I left off |
| `/submit-change` | Send to a reviewer |
| `/review-queue` | Reviewer: what is waiting |
| `/evaluate-rule` | Run a rule against a case and see which statement decided |
| `/evaluate-case` | Run a case through every rule |
| `/verify-rule` | Check a rule works by running its own Examples |
| `/which-rules-run` | Which rules the engine can run, and why any cannot |

You can also just describe what you want: "Lower the monitored path threshold to $15M".

## What changed from the first version

Gone, because the new tools do not have them: Word documents with tracked changes, follow-ups and pending entries, change-request ids (the rule is now the unit of work), the agent's saved review notes, the `/rule-history` command, and approving or sending back from chat. Claude now shows changes as a plain-English before/after.
