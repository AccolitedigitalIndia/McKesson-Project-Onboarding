---
name: diff-review
description: Reviews git diffs across the mckesson-onboard Python services, BFFs, web apps, shared packages, Helm values, Terraform docs, ADRs, and HTML design docs for Postgres deadlocks, anonymous-path DB pool exhaustion, enumeration leaks, auth/refusal parity, and cross-file doc/copy/test drift. Use when reviewing a pull request, auditing a branch diff, or checking uncommitted changes before merging.
when_to_use: Trigger on requests like "review my changes", "audit this PR", "check this diff before pushing", or "/diff-review main".
argument-hint: "[base-ref]"
allowed-tools: Read, Glob, Grep, Bash(git diff:*), Bash(git status:*), Bash(git log:*)
context: fork
---

# Diff Review

## Current working state
!`git status -sb`
!`git diff --stat HEAD`

## Workflow
1. **Resolve the diff target:** If `$ARGUMENTS` specifies a git ref (such as `origin/main` or a commit SHA), run `git diff $ARGUMENTS...HEAD`. Otherwise inspect `git diff HEAD` plus untracked files from `git status`. If empty, state that and stop.
2. **Load `CLAUDE.md` and matching reference checklists:**
   - Read repo `CLAUDE.md` (if present) so repo-specific invariants (such as `/access-denied` reference assertions) are enforced on every review.
   - Read `references/auth-and-sessions.md` when changes touch auth, sign-in, recovery, `auth_core/session_login/`, `mckesson-onboard-auth-core/`, `mckesson-onboard-authz-core/`, `mckesson-onboard-session-core/`, `mckesson-onboard-session-login/`, `mckesson-onboard-okta-client/`, `packages/js/auth/`, or either BFF.
   - Read `references/db-and-concurrency.md` when changes touch `access_repository.py`, `onboard_users.py`, `mckesson-onboard-db/`, `mckesson-onboard-user-service/`, SQL locking (`FOR SHARE` / `FOR UPDATE`), or unauthenticated endpoints hitting Postgres.
   - Read `references/docs-config-and-drift.md` whenever behavior, HTTP status codes, refusal tags, env defaults, proxy settings, UI copy, ADRs, READMEs, or HTML design docs change—grep **outside the diff** for stale references.
   - Read `references/contracts-and-workflows.md` when changes touch `mckesson-onboard-shared-api/`, `mckesson-onboard-rule-schema/`, `packages/js/api-types/`, `scripts/codegen/`, `mckesson-onboard-kafka/`, `mckesson-onboard-workflow-engine/`, `mckesson-onboard-3party-integration-core/`, `mckesson-onboard-3party-integration-storage/`, or `services/mckesson-onboard-*`.
3. **Trace sibling paths and outside-diff references:** When a change alters sign-in, recovery, status codes, env defaults, or role-pending behavior, grep sibling routers, frontend copy/comments, READMEs, `values-*.yaml`, `docs/`, and tests outside the diff for statements that are now false.
4. **Verify before reporting:** Re-read exact lines for every suspected issue. Drop any claim already prevented by a caller, schema check, or explicit guarantee.

## Noise rules
- Skip formatting, import ordering, and style nitpicks handled by repo linters/formatters.
- Flag logging changes (`mckesson-onboard-logging/` or routers) only when they risk leaking tokens, cookies, Okta payloads, PII, or misleading `client_ip` values.
- Never report a hypothetical issue without the exact file, line(s), and concrete request, transaction interleaving, or config state that triggers it.
- Cap findings at the 10 highest-impact items, ordered by severity.

## Output format
Group findings by severity (`Critical`, `High`, `Medium`). Format each item as:
- **`path/to/file:line` — Short title**
  - **Scenario / drift:** Concrete transaction interleaving, request path, or out-of-sync file/line outside the diff.
  - **Fix:** Minimal code, config, doc, or test update (plus follow-up ticket note when deferred).

If no verified issues remain, state `No verified bugs or security issues found` and list any unverified areas.
