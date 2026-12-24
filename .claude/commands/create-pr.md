---
description: Commit and push current changes, then open a GitHub PR against the branch it was cut from, with a project-specific description
argument-hint: "[--ticket MPL-###] [--no-ticket] [--draft] [--base <branch>] [extra context for the description]"
---

Commit and push the current changes, then create a pull request for the current branch. Arguments: $ARGUMENTS

Flags: `--ticket <ID>` (ticket number, e.g. `--ticket MPL-351`; `--ticket=MPL-351` also works), `--no-ticket` (PR has no ticket number), `--draft` (open as draft), `--base <branch>` (override the base). Any other text is extra context for the description.

Use `gh` for GitHub and `git` for everything else. Never merge, force-push, amend, or edit files in the repo. The one allowed edit is renaming a new migration to the right revision id, and only after the user says yes (see the Migration check). Run the steps in order.

## 1. Preflight

1. `git branch --show-current` → `HEAD_BRANCH`. If empty (detached HEAD), stop and say so.
2. Run `gh auth status`. If `gh` is missing or not signed in, stop with a clear message (install it / run `gh auth login`) before anything is committed.
3. Run `gh pr view --json url,state,baseRefName` (add `2>$null` in PowerShell or `2>/dev/null` in bash to hide the "no PR" message). If an open PR already exists for this branch, print its URL and stop; offer to update the description instead (new commits still get pushed only if the user asks).

## 2. Find the base branch

Use the first that applies:

1. `--base <branch>` in the arguments.
2. `git config branch.<HEAD_BRANCH>.vscode-merge-base` or `branch.<HEAD_BRANCH>.gh-merge-base` (strip the `origin/` prefix) — this records the branch the current branch was created from.
3. The closest ancestor among a short candidate list only: `origin/dev` plus the head branches of open PRs (`gh pr list --state open --json headRefName`), excluding `HEAD_BRANCH`. Do not scan every `origin/*` branch. For each candidate count `git rev-list --count <ref>..HEAD` and pick the smallest (ties: prefer `dev`).
4. Fall back to `dev` (the repo's default branch — **not** `main`).

`git fetch origin <BASE>` first so the comparison is current. State the chosen base and how it was found in one line. If the choice came from step 3 or 4 and is not obviously right, confirm with the user before continuing.

If `HEAD_BRANCH == BASE`, or `HEAD_BRANCH` is `dev`, `main`, `master`, or any other protected or release branch (whatever the base is, e.g. `/create-pr --base main` while on `dev`), stop: never commit or push PR work onto a long-lived branch. Ask the user for a new branch name, then `git switch -c <name>` (this carries the uncommitted changes along) and redo this step.

## 3. Ticket number

Every PR title carries a ticket ID, unless `--no-ticket` was passed. Look for the ticket in this order: an explicit `--ticket <ID>` (it wins over everything else; it must match `^[A-Z]+-\d+$`, otherwise stop and say the format is wrong, e.g. `MPL-351`), then `MPL-\d+` (also `MTIS-\d+`, `WFE-\d+`) in the arguments, then the branch name, then the branch's own commit subjects/bodies (`git log --no-merges origin/<BASE>..HEAD`; merge commits can carry other people's tickets). Never invent one.

- `--ticket <ID>` → use it as `TICKET`; skip the rest of this step. If `--no-ticket` is also given, stop and ask which one was meant.
- `--no-ticket` → no ticket. Skip the rest of this step; the title has no `[…]` prefix and "Related" says "Ticket: none".
- Exactly one found → use it as `TICKET`.
- Several found → ask which one is the PR's primary ticket (the rest go under "Related").
- None found → **ask the user** for the ticket number (e.g. `MPL-351`) and tell them they can re-run with `--ticket MPL-###` to supply it, or `--no-ticket` if there isn't one. Wait for the answer before committing or pushing anything. Accept only a value matching `^[A-Z]+-\d+$`.

## 4. Commit and push the current changes

1. `git status --porcelain`. Ignore untracked `.claude/worktrees/`. If nothing else is changed, skip to the push check at the end of this step.
2. Review what would be committed (`git diff HEAD` and the content of untracked files). **Do not stage** secrets or local-only files: `*.pem`, `*.key`, `credentials*`, `.claude/settings.local.json`, `logs/`, `node_modules/`, build output, any file whose content holds a real token, key or password, and any `.env` / `.env.*` file that git ignores (`git check-ignore`). Tracked or allowlisted env files (such as `apps/*/.env.local`) are normal changes: check their content for real secrets, and commit them if clean. List anything left out.
3. **Confirm the file list with the user before the first commit**: show every path to be committed (grouped by area) and wait for a yes. If more than about 40 files, or any generated/large file, local experiment or unrelated work in progress is among them, ask which paths belong in this PR instead of assuming.
4. Stage only the confirmed files **by explicit path** (never `git add -A` / `git add .`).
5. If a new migration is among them, run the **Migration check** (section 5) first, so a wrongly named revision is fixed before it is committed.
6. Write the commit message from the actual diff, in the repo's style:
   - Subject: `[TICKET] <scope>: <imperative summary>` (no `[TICKET]` with `--no-ticket`), under 72 chars, scope like `workflow-engine:` / `onboard-rules:` / `claude:`.
   - Body: a few lines saying what changed and why, grouped by area when it spans several. Mention ADR numbers if relevant. No secrets, PII or PHI.
   - If the changes are unrelated, make several focused commits instead of one.
   - End with the attribution line given in the session context (`Co-Authored-By: …`).
   Commit with `git commit` using a heredoc/`-F` file for the message. Never use `--no-verify`; if a hook fails, fix the cause (or report it and stop) and make a **new** commit rather than amending.
7. Push: `git push -u origin <HEAD_BRANCH>` if there is no upstream or the branch is ahead of it (plain push, never `--force`). If rejected, report why and stop.
8. If, after this, there are no commits in `origin/<BASE>..HEAD`, stop and say there is nothing to open a PR for.

## 5. Gather the change

Run, against `origin/<BASE>...HEAD`:

- `git log origin/<BASE>..HEAD --format='%h %s%n%b'` (commits, including the one just made)
- `git diff origin/<BASE>...HEAD --stat` and `--name-only`
- Read the diff itself (`git diff origin/<BASE>...HEAD`, per-area if large) so the description reflects what changed, not just commit titles.

### Migration check

If the diff adds or changes files under `packages/python/mckesson-onboard-db/migrations/versions/`, check each **new** file (`git diff origin/<BASE>...HEAD --name-status` → `A`):

Do these in order:

1. **Head first.** Run `grep -rE "^(revision|down_revision)" packages/python/mckesson-onboard-db/migrations/versions` and work out the current head(s). There must be exactly one head once this migration is added, and the migration's `down_revision` must be the head on `<BASE>`; if it forks the chain, stop and tell the user.
2. **Then the id.** A new revision id and file name must use a unique, non-numeric prefix, preferably the ticket without the dash followed by `_NNNN` (ticket `MPL-971` → `MPL971_0001_<slug>.py`, `revision = "MPL971_0001"`). Existing ids are not all ticket-based (`WFE_0001`, `MTIS_0001`, `OKTA_0001` are workstream prefixes), so any unique non-numeric prefix is acceptable, but it must not reuse an existing id. Plain numeric ids (`0012`) collide when two branches pick the same number, which is why a prefix is required. With `--no-ticket`, ask the user for a prefix. The team-skill format `DDMMYY_<SPRINT>_<TICKET>` (for example `241226_14_MPL_1234`, with `_2`, `_3` for a second revision the same day) is also accepted: it starts with a digit but is unique and never a plain number, so do not offer a rename for it. An id with `-`, `@`, `+` or `:` is refused by Alembic (every command then fails): treat it as an id to rename.
3. If a new migration has a plain numeric id or a clashing one, **stop and tell the user** which file and the id it should have. Offer to rename it (file, `revision`, the docstring header, and any `down_revision` or test that references it); this rename is the only edit this command may make, and only after a yes. Do not rewrite migrations already on `<BASE>`.

Mention each new revision id and its `down_revision` in the "Database / migrations" section.

## 6. Write the title and description

**Title**: `[MPL-###] <scope>: <imperative summary>`, e.g. `[MPL-351] authz-core: deny routes that declare no permission`. The ticket ID in square brackets is mandatory and always the prefix, except with `--no-ticket`, where the title is just `<scope>: <imperative summary>`. Keep the whole title under 100 chars. The scope follows the repo's commit style (`workflow-engine:`, `onboard-rules:`).

**Description** — fill every section from the real diff; delete a section only if it truly does not apply (keep the heading and write "N/A" for Testing and Migrations if unsure):

```markdown
## Summary
<2–4 sentences: what this changes and why. Lead with the outcome, not the file list.>

## Related
- Ticket(s): <primary ticket from the title, plus any others; "none" with --no-ticket>
- ADR(s): <e.g. ADR-0007 authorization, ADR-0008 tenancy — only if touched or relied on>

## Changes
<Grouped by area, one bullet per meaningful change. Use the repo's areas: `apps/web-*`, `apps/bff-*`, `services/*`, `packages/js/*`, `packages/python/*`, `db`, `infra/`, `docs/`/`knowledge/`, `.claude/`.>

## Security & tenancy
- **Authorization (ADR-0007)**: <every new/changed route declares @public/@authenticated/@requires/@requires_any/@trusted_service; permission checks read from the DB, not the token — or "No route changes">
- **Tenant isolation (ADR-0008)**: <how access is scoped via `tenant_scope`; confirm no path reaches another tenant's data — or "Not affected">
- **Data handling**: <no credentials, tokens, bodies or PII/PHI logged or committed — state anything notable>

## Observability (ADR-0005)
<New/changed log events (snake_case noun + past-tense verb), outbound-call timing, error envelope use — or "No backend changes".>

## Database / migrations
<Ticket-prefixed Alembic revision id(s) and their `down_revision`, upgrade/downgrade safety, backfill, ordering with other migrations — or "None".>

## Testing
- [ ] `pnpm verify` (lint, typecheck, tests, migration tests, builds)
- [ ] `pnpm lint:python` / `pnpm test` / `pnpm test:int` / `pnpm test:authz` / `pnpm test:login` / `pnpm db:test` as relevant, and `pnpm check:test-layout` when tests moved or were added
- <What was actually run and its result; new tests added; manual verification. Do not tick a box you did not run.>

## Reviewer notes
<Risky areas, decisions needing sign-off, known gaps/follow-ups, deploy or config steps (env vars like `ENVIRONMENT`, `DATABASE_URL`, `USER_SERVICE_TOKENS`), screenshots for UI changes.>
```

Rules for the text:
- Be specific and factual; no filler, no marketing tone. Do not claim tests passed unless you ran them or the user told you.
- Never include secrets, tokens, real customer data or PII/PHI. Demo data uses Patel Ophthalmology / Dr. Amit Patel only.
- If the user passed extra context in the arguments, work it into Summary/Reviewer notes.

End the description with this exact line:

`🤖 Generated with [Claude Code](https://claude.com/claude-code)`

## 7. Create

Write the body to a temp file in the scratchpad directory and create the PR (draft if `--draft` was passed):

```bash
# bash / Git Bash (use forward slashes in the path)
gh pr create --base <BASE> --head <HEAD_BRANCH> --title "<title>" --body-file <scratchpad>/pr-body.md [--draft]
```

```powershell
# PowerShell (single quotes keep `[`, `]` and `$` in the title literal)
gh pr create --base <BASE> --head <HEAD_BRANCH> --title '<title>' --body-file '<scratchpad>\pr-body.md' [--draft]
```

Use whichever matches the shell you are running in. Always pass the body with `--body-file`, never inline.

Print the PR URL, the base used, the title, and the commit(s) made in step 4. Do not request reviewers, add labels, or merge unless asked.
