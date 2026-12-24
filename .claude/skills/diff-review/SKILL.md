---
name: diff-review
description: Reviews git diffs across the mckesson-onboard Python services, BFFs, web apps, shared packages, database migrations, runner clients, Helm values, Terraform docs, ADRs, knowledge docs, and HTML design docs for permission-grant leaks across sibling routes, degraded reads masking outages on write or access-gate paths, upstream HTTP status mapping bugs, schema-to-formatter mismatches, per-request query/RPC amplification, Postgres deadlocks, enumeration leaks, and outside-diff drift. Use when reviewing a pull request, auditing a branch diff, or checking uncommitted changes before merging.
when_to_use: Trigger on requests like "review my changes", "audit this PR", "check this diff before pushing", or "/diff-review main".
argument-hint: "[base-ref]"
allowed-tools: Read, Glob, Grep, Agent, Bash(git diff:*), Bash(git status:*), Bash(git log:*), Bash(nl:*), Bash(sed:*)
context: fork
---

# Diff Review

## Current working state
!`git status -sb`
!`git diff --stat HEAD`

## Workflow
1. **Resolve the diff target:** If `$ARGUMENTS` specifies a git ref (such as `origin/main` or a commit SHA), run `git diff $ARGUMENTS...HEAD`. Otherwise inspect `git diff HEAD` plus untracked files from `git status`. If empty, state that and stop.
2. **Load `CLAUDE.md` and matching reference checklists:**
   - Read repo `CLAUDE.md` (if present) so repo-specific invariants (such as `/access-denied` reference propagation and tenancy/permission summaries) are checked on every run.
   - Read `references/migrations-and-runner-clients.md` when changes touch `migrations/versions/`, `runner_client.py`, `visibility.py`, `routes/cases.py`, `routes/workflow.py`, `cases/tasks.py`, `cases/rules.py`, or `cases/db_source.py`.
   - Read `references/db-and-concurrency.md` when changes touch `access_repository.py`, `onboard_users.py`, `mckesson-onboard-db/`, `mckesson-onboard-user-service/`, SQL locking (`FOR SHARE` / `FOR UPDATE`), correlated subqueries, or unauthenticated endpoints hitting Postgres.
   - Read `references/auth-and-sessions.md` when changes touch auth, sign-in, recovery, `auth_core/session_login/`, `mckesson-onboard-auth-core/`, `mckesson-onboard-authz-core/`, `mckesson-onboard-session-core/`, `mckesson-onboard-session-login/`, `mckesson-onboard-okta-client/`, `packages/js/auth/`, or either BFF.
   - Read `references/docs-config-and-drift.md` whenever behavior, HTTP status codes, refusal tags, env defaults, proxy settings, UI copy, ADRs, `knowledge/`, READMEs, or HTML design docs change—grep **outside the diff** for stale statements.
   - Read `references/contracts-and-workflows.md` when changes touch `mckesson-onboard-shared-api/`, `mckesson-onboard-rule-schema/`, `packages/js/api-types/`, `scripts/codegen/`, `mckesson-onboard-kafka/`, `mckesson-onboard-workflow-engine/`, `mckesson-onboard-3party-integration-core/`, `mckesson-onboard-3party-integration-storage/`, or `services/mckesson-onboard-*`.
3. **Fan out on multi-layer diffs (>5 changed files or more than one layer):** Start the subagents below in **one message** so they run in parallel and one pass does not stop early after 3–4 findings. Run them unless the `Agent` tool is unavailable; then run the passes yourself in order. Give each the diff target, the file list, the reference checklists from step 2 that apply, and the output format below, and tell it to report only, never edit:
   - **Authz & migrations auditor:** Runs Passes A and C across migrations, sibling proxy routes, visibility rules, and HTTP status mappings.
   - **Reliability, SQL & data-fidelity auditor:** Runs Passes B, D, and E across client adapters, write/gate callers, table migrations vs. formatters, and per-request query/RPC counts.
   - **Drift & tests auditor:** Runs Pass F across `CLAUDE.md`, `knowledge/`, sibling `README.md` files, `docs/`, HTML specs, Helm values, and test titles/assertions.
   - **Stack reviewers (add when the diff touches that stack):** `python-reviewer` for changes under `apps/mckesson-onboard-bff-*`, `services/`, `packages/python` and `scripts`; `react-reviewer` for changes under `apps/web-*`, `packages/js` and `scripts/codegen`. Their findings use the same severity groups and are merged with the auditors' (Blockers = Critical/High, Should fix = Medium, Nits are dropped).
   Merge the reports yourself: remove duplicates, rank by severity, and re-verify every citation (step 5) before it goes in the output. A subagent can report a line that does not exist; a finding you did not re-read is not reported.
4. **Execute all six mandatory passes (do not stop early after finding 3–4 issues):**
   - **Pass A — Permission grants & sibling routes:** For every permission code added or modified in `migrations/versions/*.py`, grep the entire repo for routes and visibility rules checking that code (including legacy proxy routes such as `/workflow/*`), and check environment guards and fallback ownership rules (such as `sales_rep_id is None`).
   - **Pass B — Degraded reads vs. write/gate callers:** For every client method that catches timeouts, connection errors, or non-200 statuses and returns an empty default (`[]`, `None`, `{}`), trace every caller. Flag any write path (`release`, `answer_task`) or access gate (`_through_a_task`) that turns an upstream outage into `404`, `409`, or `422`.
   - **Pass C — Upstream HTTP status mapping:** Trace `401`, `403`, `404`, `422`, and `5xx` from downstream services through to the BFF response status and error envelope.
   - **Pass D — Schema vs. formatter parity:** Whenever SQL reads typed value columns, inspect the `CREATE TABLE` migration to confirm no column (e.g. `value_date`) is omitted and numeric formatting respects `data_type` (do not truncate decimals with `:.0f`).
   - **Pass E — Per-request query & RPC budget:** On by-id endpoints, flag full-tenant scans, correlated `jsonb_path_exists` subqueries, and duplicate runner/DB calls within one request.
   - **Pass F — Outside-diff drift:** Grep `CLAUDE.md`, `knowledge/`, sibling `README.md` files, `docs/`, and tests for statements contradicted by the diff.
5. **Verify exact citations:** Re-read every cited file region with line numbers (for example `nl -ba <file> | sed -n 'start,endp'`) before reporting. Never write approximate citations such as `:~148`; drop or re-verify any finding whose exact line numbers are not confirmed against the target files.

## Noise & ranking rules
- Always emit `Critical` and `High` security, authorization, and outage-masking bugs before `Medium` performance, data-display, or doc items.
- Skip formatting, import ordering, and style nitpicks handled by repo linters/formatters.
- Flag logging changes (`mckesson-onboard-logging/` or routers) only when they risk leaking tokens, cookies, Okta payloads, PII, or misleading `client_ip` values.
- Never report a hypothetical issue without the exact file, verified line(s), and concrete request, transaction interleaving, or config state that triggers it.

## Output format
Group findings by severity (`Critical`, `High`, `Medium`). Format each item as:
- **`path/to/file:line` — Short title**
  - **Scenario / drift:** Concrete transaction interleaving, request path, caller chain, or out-of-sync file/line outside the diff.
  - **Fix:** Minimal code, config, doc, or test update (plus follow-up ticket note when deferred).

If no verified issues remain, state `No verified bugs or security issues found` and list any unverified areas.

End every review with a single compact footer line listing all six passes and noting any pass that produced zero verified issues:
`Passes checked: A (...), B (...), C (...), D (...), E (...), F (...)`
