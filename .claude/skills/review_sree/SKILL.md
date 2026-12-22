---
name: review_sree
description: PR review for this repo that checks six things in one pass - code quality, violations of the design docs (ADRs, knowledge, docs), edge-case bugs, UI-to-backend integration breaks, cross-tenant data access, and role/permission (RBAC) gaps. Use when the user says "review_sree", "review this PR", "review my changes", "review PR 123", or asks for a review before merging.
when_to_use: Trigger on "/review_sree", "/review_sree 156", "review this PR", "check this change against the design docs", "any cross-tenant or permission problems in this diff".
argument-hint: "[PR number | branch | base-ref]  (default: the current branch against origin/dev)"
allowed-tools: Read, Glob, Grep, Agent, Bash(git diff:*), Bash(git status:*), Bash(git log:*), Bash(git fetch:*), Bash(git show:*), Bash(git merge-base:*), Bash(gh pr view:*), Bash(gh pr diff:*), Bash(nl:*), Bash(sed:*)
---

# review_sree

Review one change for six things. Report only what is wrong. Read-only: never edit, commit, push, comment on the PR or run
tests/itests (the PR build runs them).

## 1. Get the change

- `$ARGUMENTS` is a PR number: `gh pr view <n> --json title,body,baseRefName,headRefName,files` and `gh pr diff <n>`; if
  `gh` fails, `git fetch origin pull/<n>/head:pr-<n>` and diff `origin/<base>...pr-<n>`.
- `$ARGUMENTS` is a branch or ref: `git diff origin/dev...<ref>`.
- Nothing given: `git diff origin/dev...HEAD` (fetch `origin dev` first), plus `git status` for uncommitted files.
- Empty diff: say so and stop.
- Read the PR title, description and the commit messages: the stated intent is what the code is checked against.
- Read every changed file in full around each hunk, not only the diff lines. For a diff over ~40 files, or one that crosses
  backend and frontend, split the work between parallel read-only subagents by area and merge their findings.

## 2. Load the standards the change is judged against

Always read `CLAUDE.md` (stack, auth, tenancy, staff tasks, logging, integrations, conventions). Then, by what the diff touches:

| Diff touches | Read |
|---|---|
| any route, auth, session, permission | `knowledge/architecture-decisions/0006-server-side-sessions.md`, `0007-shared-authorization-interceptor.md`, `0009-dev-qa-password-sign-in.md` |
| tenants, scope, visibility, "who sees what" | `0008-tenancy-internal-and-external.md`, `knowledge/context/task-driven-case-queue.md`, `services/mckesson-onboard-workflow-runner/src/app/visibility.py`, `packages/python/mckesson-onboard-db/src/mckesson_db/access.py` |
| backend code | `0005-application-logging.md`; the `add-logging` and `python-code-quality` skills |
| frontend code | the `react-code-quality` skill; `packages/js/api-types/` |
| audit, state-changing routes | `0012-audit-store.md` |
| workflow, Temporal | `0010-temporal-orchestration.md`; `services/mckesson-onboard-workflow-runner/README.md`, `PROGRESS.md` |
| third-party calls | `0011-third-party-integration-framework.md` and `packages/python/mckesson-onboard-3party-integration-core/README.md` |
| migrations, models | `packages/python/mckesson-onboard-db/README.md`; the current Alembic head (`down_revision` of the new file) |
| Helm, Terraform, pipeline | `infra/devops/docs/`, `infra/terraform/README.md` |
| tests | `docs/testing-standard.md` |
| any behaviour a doc describes | `PROJECT_STRUCTURE.md`, `docs/`, `knowledge/`, the service's own `README.md`, `docs/design/*.html` |

A doc that is open to interpretation is not a violation: report a design violation only when you can quote the sentence that
the change contradicts. If the change makes a doc wrong, that is a finding too (the doc must change in the same PR).

## 3. The six checks (run all of them; do not stop after the first few findings)

### A. Code quality
- Typing, error handling, async misuse, dead code, duplicated logic that a shared helper already covers, names that lie, a
  function doing two jobs, magic values that exist in `@mckesson/api-types` / shared Pydantic models.
- Repo conventions from `CLAUDE.md`: logger from `mckesson_logging` (no `print`, no raw `logging`), event names
  `snake_case` noun + past-tense verb, `category`/`outcome` from the closed lists, no silent `except`, no catch-`Exception`-to-500,
  no PII/PHI/credentials/bodies in logs, `@audited` on every new route that changes a value or status, tests in `tests/` or
  `itests/` as the testing standard says, TanStack Query/Router/Form (no raw `fetch` in components), strict TypeScript.
- A new migration: unique non-numeric revision id, a single Alembic head, `down_revision` is the head on the base branch, no
  import of application code in the file (a frozen snapshot).
- Skip what ruff, prettier or mypy already enforce.

### B. Design docs
- Compare the change with the ADRs, `knowledge/`, `docs/` and the READMEs loaded in step 2. Report: a rule the change breaks
  (quote the sentence and the file), a documented default or status code the change alters without updating the doc, a
  design decision re-opened silently, a "not yet built" item built or a built item removed without the doc following.
- Grep outside the diff for statements the change makes stale (CLAUDE.md, READMEs, test names and titles, Helm values comments).

### C. Edge-case bugs
For every changed function, route and query, walk these and report the ones that can really happen:
- Null/empty/missing input, an empty list, a single item, a very large list, duplicates, unicode and whitespace, a date or
  number at its boundary, an invalid enum, an id that does not exist.
- State: a retry, a repeated call (idempotence), two callers at once (race, lost update, double submit), a call in the wrong
  status, a half-finished operation (what is committed when the second step fails), a disabled/deleted/revoked actor.
- Failure of a dependency (timeout, 4xx/5xx, malformed answer): is a degraded "empty" read ever used by a write or an access
  decision? Is a 5xx turned into a 404 or an allow? Is the error shown to the user with its reference?
- SQL: a join that multiplies rows, an `OR` that widens a filter, a missing `NULL` case (`!=` with a nullable column),
  pagination without a stable order, `FOR UPDATE`/`FOR SHARE` lock order, an N+1 per request, a full-tenant scan on a by-id route.
- Time: time zones, business-day maths, a timer that survives a deploy.
- Migrations: re-run safety, data already in the table, large-table locks, downgrade, ordering with other branches.

### D. UI-to-backend integration
- Every changed request/response: the Zod schema in `@mckesson/api-types`, the Pydantic model, the BFF proxy and the service
  route must agree on field names, optionality, enums, nullability and types (a new field is added in all of them, and the
  `scripts/codegen` contract check still passes). API paths come from the `api.ts` constants, not string literals.
- The BFF maps every upstream status correctly: 401/403/404/409/422/5xx are not collapsed into one status; the error envelope
  `{"error": {"code","message","reference"}}` is kept and the UI shows the `reference`; any API 403 goes to `/access-denied`.
- The UI reflects what the backend enforces: a button or tab shown to a role the backend refuses (or hidden from one it
  accepts), a query key that does not include what the answer depends on (tenant, role, filter), a mutation that does not
  invalidate the lists it changes, loading/empty/error states, a stale cache after sign-out or role change.
- A backend change that a deployed UI build still on the old contract would break (rolling deploy, order of release).

### E. Cross-tenant data access (ADR-0008)
- Every query, repository method, proxy call and cache that returns or changes tenant-owned data: is it limited by
  `tenant_scope` / `TenantScope` (no tenants means nothing)? Does the by-id read or write check the row's tenant against the
  caller's scope and answer a foreign id exactly like a missing one (404, same text, same timing class)?
- Joins and sub-selects that reach another tenant's rows; a list/count/aggregate/export/search that ignores the scope; an
  `IN` or `OR` that widens it; a service-to-service call that forwards no tenant or trusts a tenant from the request body or a
  header; an id taken from the URL and not checked against the body; logs, events, outbox rows, audit records, files and
  cache keys that mix tenants.
- The super tenant (McKesson) means visibility only, not extra permissions. A staff user with several tenants: roles are the
  union, scope is the union. An external user with several customer tenants: each site's data stays separate.
- New code that reads a tenant from the token instead of the database, or that adds an "everything" scope for a caller who
  should not have it. Enumeration: does a different answer for "exists elsewhere" vs "does not exist" leak a tenant's ids?

### F. Role-based access (ADR-0007)
- Every new or changed route declares exactly one of `@public`, `@authenticated`, `@requires`, `@requires_any`,
  `@trusted_service`/`@trusted_service_for`; the permission code is the right one, not a sibling's (check the permission matrix
  in `mckesson_db.permission_matrix` and the migrations that map codes to roles). A route and its sibling/proxy/legacy route
  that do the same thing must have the same requirement.
- Permissions are read from the database on every call, never from a token, a cookie or the request body. A store error is
  a 503, never an allow. A service caller is refused on a user route and the reverse.
- A permission added or mapped by a migration: which roles gain it, does any role that held nothing now get a sign-in, do
  production and dev/QA differ on purpose, is the code also in the matrix module and the Permissions page?
- Visibility rules (`app/visibility.py`): task/case/queue access by role (team lead, specialist, case owner, full-view
  roles) is applied on every read and write path of the change, including events, outbox, uploads and the view template.
- Role-gated UI: the staff app and customer app gate by the permissions the backend returns, not by role names hard-coded.
- Privilege boundaries: an editor approving their own draft, an assigner picking an owner outside their pool, a department
  lead acting on another department, a disabled or revoked user still holding a session, an admin-only action reachable by a
  non-admin proxy.

## 4. Verify before you report

- Re-read each finding's exact lines (`nl -ba <file> | sed -n 'a,bp'`) and cite `path:line`. No approximate line numbers.
- Trace the claim to a real caller or input: if no caller can reach the bad state, drop the finding or mark it a nit.
- Do not report formatting, import order, naming taste, or anything a linter already catches.
- Do not report a pre-existing bug the change did not touch, unless the change relies on it; if you mention one, label it
  `pre-existing`.

## 5. Output

Raw markdown only: no preface, no "Written for" line, no closing question, no "checked and fine" or "what is good" section
(the user's standing rule: findings only). Put it in one fenced block so it can be pasted straight into the PR.

Start with one line: `Verdict: <approve | approve with nits | changes requested>` and the count per severity. Then the findings,
most severe first, each as:

```
### <n>. [<severity>] <area: quality | design | edge case | UI-BE | tenancy | RBAC> - <one-line claim>
`path:line`
<What is wrong, and the concrete input, state or caller that triggers it, in two to four sentences.>
**Fix:** <the smallest change that fixes it>
```

Severities: **Blocker** (cross-tenant access, a missing or wrong permission, data loss/corruption, a broken contract, an outage),
**Should fix** (a real bug on a reachable edge case, a design/doc violation, a missing test for the new behaviour),
**Nit** (small and safe to leave). If there are no findings, the whole output is `Verdict: approve` and nothing else.
