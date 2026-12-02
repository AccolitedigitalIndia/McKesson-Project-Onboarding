# rule-editor plugin (Cowork)

Lets a business user change OnBoard's onboarding rules by chatting in Cowork. The plugin is a skill (agent instructions), slash commands, and a connection to the `onboard-mcp` server. It runs nothing itself.

```
Cowork -> this plugin -> onboard-mcp (mcp/onboard-mcp, POST /mcp) -> onboard-rules (services/onboard-rules) -> database
```

## Start the stack

```powershell
cd services\onboard-rules; poetry install --no-root
poetry run uvicorn onboard_rules.main:app --app-dir src --port 8004     # loads 14 sample rules

cd mcp\onboard-mcp; poetry install --no-root
poetry run uvicorn onboard_mcp.main:app --app-dir src --port 8005
```

## Build and install

1. Build a zip for the user you want to be (alex and blake are authors, riley is a reviewer):

   ```powershell
   python plugins\rule-editor\build_plugin.py --user alex
   ```

   This writes `plugins/rule-editor/dist/rule-editor-alex.zip` with `.mcp.json` pointing at `http://localhost:8005/mcp` (change with `--mcp-url`) and the user's name as the `X-Actor` header.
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
| `/approve-change` | Reviewer: approve a change (with an effective date) or send it back with a reason |

You can also just describe what you want: "Lower the monitored path threshold to $15M".

## What changed from the first version

Gone, because the new tools do not have them: Word documents with tracked changes, follow-ups and pending entries, change-request ids (the rule is now the unit of work), the agent's saved review notes, the `/rule-history` command. Approving and sending back are back in chat, for reviewers only (`/approve-change`). Claude now shows changes as a plain-English before/after.
