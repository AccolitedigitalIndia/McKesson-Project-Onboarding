---
name: sree_reviews
description: PR review for this repo. Runs independent review rounds (four, or up to six by area on a big diff) (each with no knowledge of the others) over fifteen checks - code quality, design-doc violations (every markdown file), edge-case bugs, UI-to-backend breaks, cross-tenant access, RBAC, test adequacy, security, Temporal safety, deploy/config, PR hygiene, UI quality, workflow task assignment, case/task queue logic, dev/QA deployment breakage - merges them into the top 10 unique Critical and High findings, and posts them on the PR as the user's own line-anchored review. Use when the user says "sree_reviews", "review this PR", "review PR 123", or asks for a review before merging.
when_to_use: Trigger on "/sree_reviews", "/sree_reviews 156", "review this PR", "check this change against the design docs", "any cross-tenant or permission problems in this diff".
argument-hint: "[PR number | branch | base-ref] [--no-post]  (default: the current branch against origin/dev; --no-post shows the findings and posts nothing)"
allowed-tools: Read, Write, Glob, Grep, Agent, Bash(git diff:*), Bash(git status:*), Bash(git log:*), Bash(git fetch:*), Bash(git show:*), Bash(git merge-base:*), Bash(git rev-parse:*), Bash(gh pr view:*), Bash(gh pr diff:*), Bash(gh api:*), Bash(gh repo view:*), Bash(nl:*), Bash(sed:*), Bash(python3 -I .claude/skills/sree_reviews/pr_facts.py:*)
---

# sree_reviews

Review one change for fifteen things (the six main checks A-F, six more G-L, and three impact checks M-O). Report only what is wrong.

How a run works (details in step 6):
1. **Four independent rounds.** The orchestrator (you) gets the PR's code (step 0), computes the mechanical facts with a script
   (step 0.5), then starts **fresh subagents in one message** (four; up to six by area on a big diff), each briefed only with the PR ref,
   those facts, its focus and owned checks (step 6) and the instructions of steps 0-5. A round never sees another round's findings,
   the orchestrator's notes or the user's earlier reviews: no context carried over.
2. **Merge.** The orchestrator removes duplicates across the rounds, re-verifies each finding against the code, keeps only
   **Critical** and **High**, and ranks the **top 10 unique** ones.
3. **Post.** The top 10 are posted on the PR as one review under the user's own GitHub login, each comment on its file and exact
   line (step 7). `--no-post` stops after step 6 and prints the findings.

Never edit, commit or push repo files and never run tests/itests (the PR build runs them). The only write to GitHub (besides the
notes of step 8) is the review of step 7: with findings it is submitted as **Request changes**; with **no** Critical or High
finding it is submitted as **Approve**.

## 0. Get the PR's code locally (first step, for a PR number or a branch other than the current one)

The diff alone is not enough: read whole files, callers and sibling routes, not only the changed lines.

- **Default: fetch only.** `git fetch origin dev` and `git fetch origin pull/<n>/head:pr-<n>` (a branch: `git fetch origin <branch>`).
  Read with `git show pr-<n>:<path>` and `git diff origin/dev...pr-<n>`. The user's checkout, branch and files stay untouched:
  never `git checkout`/`switch`/`reset` and never stash for a review.
- **Worktree only when lint or type checks must run on the PR's code** (ruff, mypy; never tests or itests): ask the user first
  and name the folder (`git worktree add <folder> pr-<n>`); remove it afterwards only if you created it and the user agrees.
- **Someone else's PR**: never commit, push to it or change its branch; the only thing written to it is the review of step 7
  (the user asked for that when they invoked this skill). Say in the report which ref and commit
  (`git rev-parse --short pr-<n>`) was reviewed.
- Reviewing the current branch (nothing given): no fetch of a PR is needed; use step 1.

## 0.5 Compute the mechanical facts (orchestrator, before the rounds)

Things a script can decide are not left to a round's memory. For a PR number run
`python3 -I .claude/skills/sree_reviews/pr_facts.py <n>` (read-only; needs `pr-<n>` and `origin/dev` from step 0). It prints:
the Alembic heads of `origin/dev` and of the PR, the revisions the PR adds, **the heads dev would have after the merge**
(exactly one is required) and whether the PR's first revision revises dev's current head, markdown files outside the diff that
name a changed file, **markdown lines (CLAUDE.md first) that mention a concept the diff adds or removes** (a permission or
role code, a route path, a CONSTANT; docs the PR edits are searched whole, because the stale sentence is usually outside the hunks),
**the functions and classes the diff adds or changes that no test file mentions**, and changed markdown files whose first lines
still read "draft", "design only" or "no code changed".
Put its output **verbatim** in every round's prompt as "Facts" (it is data, not an opinion about the change). A head count other
than one after the merge, or a first revision that does not revise dev's head, is a Critical finding (check O) without further proof; each listed markdown line is
read by a round for check B (a sentence the change makes false is a finding), and each function without a test mention is
checked by a round for check G (tested another way, or a High finding when it carries new permission, tenant or status behaviour). If the script fails, say so and compute the same facts by hand.

**Known findings (orchestrator only).** Run `python3 -I .claude/skills/sree_reviews/pr_facts.py <n> --known`. It lists the signed-in
user's earlier review comments on the PR, each with its state (resolved or open; answered by the user, replied by others, or no
reply). This list is **never** put in a round's prompt (the rounds stay independent); it is used at the merge (step 6, item 2b).

## 1. Get the change

- `$ARGUMENTS` is a PR number: `gh pr view <n> --json title,body,baseRefName,headRefName,files` and `gh pr diff <n>`; if
  `gh` fails, diff `origin/<base>...pr-<n>` from the ref fetched in step 0.
- `$ARGUMENTS` is a branch or ref: `git diff origin/dev...<ref>`.
- Nothing given: `git diff origin/dev...HEAD` (fetch `origin dev` first), plus `git status` for uncommitted files.
- Empty diff: say so and stop.
- Read the PR title, description and the commit messages: the stated intent is what the code is checked against.
- Read every changed file in full around each hunk, not only the diff lines. For a diff over ~40 files, or one that crosses
  backend and frontend, split the work between parallel read-only subagents by area and merge their findings.

## 2. Load the standards the change is judged against

Always read `CLAUDE.md` (stack, auth, tenancy, staff tasks, logging, integrations, conventions). Three generated context
documents sit in `knowledge/context/`; read the ones that match the diff (each says when and how it was generated, and the
branch under review may be ahead of it, so check its migrations and routes against it):

- `access-matrix.md` - roles, permissions, who holds what, member counts, internal tenants, and the routes that require each
  permission (checks E, F). A permission held by no role, or a route whose permission no role holds, is worth a look.
- `api-contract-map.md` - every backend route with its declared authorization, who may call which service, outbound service
  calls, and which UI files use which `API_PATHS` constant (checks D, E, F, J).
- `db-schema-snapshot.md` - tables, columns, keys, constraints and indexes of the dev database (checks C, E).
- `ui-access-map.md` - every UI route with its guard, the API paths it reaches and the matched BFF authorization (checks D, F, L).
  A page gated by role name whose API needs a permission no such role holds is a finding.
- `env-parity.md` - dev vs QA settings and secret names per service (check J). A new setting present in one environment only
  must be explained in the PR.
- `visibility-matrix.md` - who sees which case and task, hand-written from `visibility.py` (checks E, F). A change to
  `visibility.py` without a change to this file is a finding (check K).
- `lessons-learned.md` - the incident checklist (past outages and their causes); apply each line that matches the diff (all checks).
- `known-gaps.md` - TODO/FIXME markers in the code; use it to tell a new gap from a known one (not CI-checked).
- `access-matrix-notes.md` - pending permission changes from open PRs (e.g. ROLE_0005); do not report a role as
  under-permissioned when a pending PR is about to map it.

Also read `.github/pull_request_template.md` for check K (intent, risk areas, verification). `api-contract-map.md`,
`ui-access-map.md` and `env-parity.md` are regenerated by `python3 -I .claude/skills/sree_reviews/gen_context.py code` and
checked in CI (`context-docs.yml`): a route, UI route or setting change that did not update them fails the check.

Then, by what the diff touches:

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
| security-relevant code (input, SQL, secrets, logs, error text) | `0005-application-logging.md`, `0007-shared-authorization-interceptor.md`, the `github-security-fixer` skill |
| frontend pages and components | `packages/js/ui/` (shared components), `packages/js/design-tokens/` |
| any behaviour a doc describes | `PROJECT_STRUCTURE.md`, `docs/`, `knowledge/`, the service's own `README.md`, `docs/design/*.html` |

A doc that is open to interpretation is not a violation: report a design violation only when you can quote the sentence that
the change contradicts. If the change makes a doc wrong, that is a finding too (the doc must change in the same PR).

## 3. The fifteen checks (run all of them; do not stop after the first few findings)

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
- **Every markdown file, not only the ones in the table of step 2**: for each role name, permission code, route path, env var,
  status code, migration id or event key the change adds, removes or alters, `git grep -n` it in all `*.md` files of the base
  (`CLAUDE.md`, `README.md`s, `knowledge/`, `docs/`, `PROGRESS.md`) and read each hit. A sentence the change makes false is a
  finding (quote it with its file and line); an MD file that states the new behaviour wrongly or not at all in a place that
  should is one too.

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

### G. Test adequacy
- Every new behaviour, branch, error status, edge case from check C, permission rule from F and tenant rule from E has a
  test in the right place (`tests/` unit, `itests/` integration, `testing/` helpers, see `docs/testing-standard.md`); a test that
  opens a database is in `itests/`.
- The test would fail without the change (an assertion on a value the old code also returned proves nothing); mocks are not
  so wide that the real code path is never run; a fixture does not hide the tenant or role under test; no test that only
  passes because of ordering, time, or data left by another test.
- A changed behaviour whose old test was edited to pass: is the old assertion still meaningful? A deleted test: why?
- A migration has a test (head, revision chain, upgrade and downgrade where the repo tests them); a new frontend component
  with logic has a unit test.

### H. Security (beyond tenancy and permissions)
- Secrets, tokens, keys or passwords in code, tests, Helm values, scripts, docs or logs; a value that should come from Key
  Vault or the environment written into the repo or a database row.
- PII/PHI (names, emails, phones, addresses, DEA/NPI/licence numbers) or credentials/bodies in a log line, an event, an error
  message, a metric label, a trace attribute or a file name; vendor error text shown to a user.
- Injection and unsafe input: SQL built from strings, `text()` with interpolated values, shell or path built from input,
  unvalidated URLs fetched by the server (SSRF), unsafe deserialisation, regex that can blow up, file upload type/size/name
  not checked, HTML rendered from data without escaping (`dangerouslySetInnerHTML`), open redirects, CORS or cookie flags loosened.
- Authentication and session handling: a new unauthenticated path, rate limit missing on a sign-in or recovery route, a
  response that tells an attacker whether an account exists, a token or cookie kept longer than intended.
- A new dependency or image: pinned, from a trusted source, needed.

### I. Temporal and workflow safety (ADR-0010)
- Workflow code (`app/temporal/`, the workflow engine package, the controller) stays deterministic: no wall clock, random,
  network or database call inside workflow code; a change to the order or kind of commands needs `workflow.patched` /
  versioning, or in-flight cases break on replay.
- A published workflow version is never edited in place; a change goes in as a new release revision (`WFR_*`), with the right
  approver and `APPLY_WORKFLOW_RELEASES` behaviour. A renamed role or event key is migrated everywhere it is stored (tasks,
  outbox, queues, draft versions).
- Activities, event handlers and the outbox are idempotent (a retry or a duplicate delivery changes nothing twice); a
  timer, schedule or signal survives a deploy and a worker restart; timeouts and retry policies are set on every outbound call.
- Failure is modelled in the workflow (a task for the team lead), not swallowed in code; a call that "cannot fail" still has an
  answer for `error`.

### J. Deploy and configuration
- Every new env var, secret, key name or service URL is in the Helm values for **each** environment that runs the code (dev
  and QA; check `values-*-dev.yaml` and `values-*-qa.yaml`), in the `secrets:` list when it comes from Key Vault, and in the
  service's README/config validation; a missing required value fails at start-up with a clear message, not at the first request.
- Something that must exist before the code ships (a vault secret, an identity and its role, a Terraform apply, a database
  migration, a Temporal search attribute) has an automated step in the pipeline or a documented one, in the right order.
- Rolling-deploy compatibility: old and new pods run side by side, so a migration must work with the previous release's code,
  and an API change must not break the previous UI/BFF build. A migration that cannot be undone is called out.
- A new service or image is in `images.json`, the rollout check, the network policies and the identity/Terraform lists; the
  chart renders for every environment (`releases.sh <env> render`); connection pools and replica counts respect the database
  connection limit of the environment (dev and QA run a small server).
- Azure or cluster changes made by hand are mirrored in `infra/terraform`.

### K. PR hygiene
- The PR has a ticket id in the title, a description that matches the diff (no claim the code does not meet, no change the
  description does not mention), and a testing section that says what was actually run.
- Scope: unrelated changes, drive-by refactors, reformatted files, generated or local files (`.env`, logs, lock-file churn,
  `.terraform.lock.hcl`), commented-out code and leftover debug code mixed into the change.
- One logical change per PR; a migration or release that other branches depend on is called out; a doc, ADR or CLAUDE.md the
  change makes stale is updated in the same PR.

### L. UI quality
- Accessibility: every control reachable and usable by keyboard, a visible focus state, labels and `aria` on inputs and icon
  buttons, error messages tied to their field, contrast from the design tokens, no information carried by colour alone,
  headings and landmarks in order, modals trap and restore focus.
- States: loading, empty, error (with the reference) and no-permission are all handled; double-submit is prevented; a long list
  paginates; text does not overflow at narrow widths; copy is consistent with neighbouring screens.
- Uses the shared components and design tokens (`@mckesson/ui`, `design-tokens`) instead of one-off styles; no `console.*`
  logging; TanStack Query for server state; forms through TanStack Form with the Zod schema from `@mckesson/api-types`.

### M. Workflow-engine task assignment (impact check)
Applies when the change touches a role, a permission, a role-permission mapping, a task, an owner or assignment rule, the runner,
the workflow engine or `visibility.py`. Trace the change through `services/mckesson-onboard-workflow-runner`:
- Which of `ACT`, `VIEW`, `RETRY` (`app/permissions.py`) and `REASSIGN_PERMISSION`/`_check_assignee` (`routes/tasks.py`) does a
  role gain or lose, and what can that role now do to a task assigned to someone else (complete it, retry it, reassign it)?
- `POST /tasks/{id}/assign` still admits only the department's own team lead, to a specialist of that department in the case's
  tenant; `app/visibility.py` rules (full-view roles, case owner, department lead, department specialist, other roles) give the
  same answer as before for every role the change touches; a task whose assignee loses a role still goes back to the lead.
- Owner assignment: the round robin and the owner pool (`owner_pool_tenants`, `staff_in_pool`, `auto_assign_owner`, the
  `onboarding.specialist` / `onboarding.team_lead` fallback) and the user-service rule that an internal role must carry an
  active permission (`role_has_no_permissions`): a role that gains or loses its only permission changes who may be assigned or
  signed in.
- The published workflow's role keys (`for_role`, `RENAMED_ROLES`, `config.task_type`) still resolve to a role that exists and
  holds what the task needs, in dev, QA and production.
Report only a concrete path: which role, which task state, which call, what changes.

### N. Case and task queue logic (UI and BFF impact check)
Applies to the same changes, and to any change of `apps/mckesson-onboard-bff-internal/src/app/cases/`, `routes/queue.py`,
`routes/workflow.py`, `apps/web-internal/src/features/queue|case/` or `@mckesson/api-types` staff roles.
- Which tabs does each affected role get? `ROLE_TABS` and `BROAD_TABS` need `queue.view_team` or `case.view_cross_team` from
  the database (`role_tabs`); the UI's `queueRolesOf`/`landingFor` use role names and `StaffRole`, so a role the UI does not
  list (for example a department team lead) gets no dashboard whatever its permissions. A tab shown that the API refuses, or the reverse, is a finding.
- Actions: `ACTION_PERMISSION` (`assign_owner` needs `task.reassign`, `release` needs `case.release`) and `ACT_PERMISSIONS`
  against what the role now holds; "an action's code alone opens no case" (needs `queue.view_own` too).
- Case and task lists, counts and the case page apply `visibility.py`; a role that now signs in (it held nothing before) is
  walked through sign-in, landing page, queue, case page and one action, and each step is stated.
- Tests that assert a role's tabs or permissions (`tests/test_queue.py`, `test_authz.py` EXPECTED tables, itests that expect a
  role to hold nothing) still hold.
- **Walk every role through a new filter.** When the change adds or narrows a filter on the case or task list (for example the
  runner's visible-case set), take each role in `ROLE_TABS` and its tab selectors in `cases/rules.py` (the sales rep, the owner,
  a status flag, an open task) and say, per role, whether a case the tab shows today still passes the filter. A tab whose
  cases are chosen by something the filter does not know (the Sales AE's rep on the case) loses them: a finding. The mock source
  returns "no filter", so unit tests pass and hide it; ask for a DB-source test of that role.
- **Same rule, every path.** A rule added to the list route (the queue) must also hold on its siblings: notifications, the
  action routes (`_checked_case`), the case page, counts, exports and the runner's own task/case routes. List each path that
  reads cases with `in_scope(...)` or the old rule, and say which ones the change leaves behind.
- **An upstream answer that is not a 200 on an access path.** Map each status deliberately: 401 (service key wrong or rotated)
  is an outage (502/503), a person-level 403 may be "no cases", 404 and other 4xx are a version mismatch (502), 5xx is 503.
  An empty list that stands for "the call failed" is a finding.

### O. Will it break the dev or QA deployment?
Walk the pipeline in order (`infra/devops/`, `.github/workflows/`, `releases.sh <env> ...`) for the change, for dev and for QA:
- **Migration step**: `alembic upgrade head` needs exactly one head. Compute the heads of the base and of the PR
  (parse `revision`/`down_revision` of every file; do not trust a grep): after merging the PR into the code on **dev** there must be
  one head, and the PR's first revision must revise dev's current head. Only dev counts: other open PRs that revise the same
  parent are not this PR's problem (whichever merges second rebases) and are not reported. A migration
  that raises when a role, permission or table is missing (`_require`) is checked against what dev and QA actually hold (the
  `db-schema-snapshot.md`/`access-matrix.md` and earlier revisions), including data an earlier hand change or a test seed
  may have altered. Re-run safety, lock time, and whether the previous release's pods still work on the new schema.
- **Synced secrets, Helm values, images, rollout, smoke test, temporal check, post-deploy check**: a new setting, secret, image or
  route is present in both environments (see check J); a changed health or readiness path; a changed connection count against
  the 40 usable connections of dev/QA.
- **Promotion**: a change that is correct in dev but depends on data, a seed or a workflow release that QA lacks
  (`APPLY_WORKFLOW_RELEASES`, `PWLOGIN_*`, `ASSIGN_0001` apply in dev/QA/local only; production differs on purpose).
- State the verdict per environment: "dev: <passes | breaks at step X because Y>", "QA: ...". A breakage is Critical.

## 4. Verify before you report

- Re-read each finding's exact lines (`nl -ba <file> | sed -n 'a,bp'`) and cite `path:line`. No approximate line numbers.
- Trace the claim to a real caller or input: if no caller can reach the bad state, drop the finding or mark it a nit.
- Do not report formatting, import order, naming taste, or anything a linter already catches.
- Do not report a pre-existing bug the change did not touch, unless the change relies on it; if you mention one, label it
  `pre-existing`.

## 5. What a round returns

A round (subagent) returns **only** one JSON object, no prose, and posts nothing:
`{"findings": [<finding>...], "ledger": {"<check letter>": "<what it read or searched, one line, naming files>"}, "notes": ["<note>", ...]}`.
`ledger` has one entry for every check the round owns (step 6); it is how the orchestrator sees that a check was really worked. `notes` (at most 5, one sentence each, plain text) says what the
round lacked or found hard: knowledge it had to build or could not find, a check of the fifteen that had no good home for
something it saw, a context document that was stale or missing, a file it could not read. No finding text, no secret, no
person's name or email, no PR text copied. `[]` when there is nothing to say. Each finding:

```
{"severity": "Critical|High", "area": "quality|design|edge case|UI-BE|tenancy|RBAC|tests|security|workflow|deploy|PR|UI",
 "path": "<repo path>", "line": <line in the PR's version of the file>, "claim": "<one line>",
 "detail": "<what is wrong and the concrete input, state or caller that triggers it, 2-4 sentences>", "fix": "<smallest fix>"}
```

Severities (nothing below High is reported; drop nits, taste and pre-existing bugs the change does not rely on):
**Critical** = cross-tenant access, a missing or wrong permission, a secret or PII leak, data loss/corruption, a broken
contract, a workflow replay break, an outage, a failed dev or QA deployment (including two Alembic heads).
**High** = a real bug on a reachable edge case, a design/doc violation you can quote, a missing test for new security or
permission behaviour.
`line` must be a line of the new file that appears in the PR diff when one exists (an added or context line); otherwise the
nearest changed line of the same file. A round with nothing Critical or High returns `"findings": []`.

## 6. Run the rounds, merge, rank

1. After step 0.5, start **all rounds in a single message** (`Agent` calls, general-purpose, read-only, in parallel). One
   round reading everything catches a given issue less than half the time (a round makes only 10-30 tool calls), so coverage is
   built in three ways: every check has **two owners**, a big diff is **read by area**, and every round **shows what it read**.
   Each round also keeps the baseline (steps 0-5: it reports anything it sees in any check) but works its **owned checks line by
   line before anything else**.

   **Small diff** (the Facts say `single area`, 25 changed files or fewer): **four rounds**, each check owned by two of them:
   - Round 1, **security and access**: E, F, H, M, plus C, G, K.
   - Round 2, **correctness and edge cases**: C, D, I, N, plus B, E, L, O (and every upstream status mapping, check N last bullet).
   - Round 3, **impact**: M, N, O, J, plus A, F, H, I (walk each role through each filter; every sibling path of a changed rule;
     the migration, secret and rollout steps for dev and QA).
   - Round 4, **docs, tests and hygiene**: A, B, G, K, L, plus D, J (every markdown line of the Facts, the tests that would fail
     without the change, the PR description against the diff).

   **Large diff** (the Facts say `sharded`: more than 25 changed files): the Facts list up to three areas. For **each area** start
   **two rounds**, so up to six: a **code** round owning A, C, D, E, F, H, I, J, M, N, O and a **review** round owning B, D, E, F,
   G, K, L, M, N (so D, E, F, M, N are owned twice per area). A round reads **its area's files in full** and may read other files
   only to trace a caller, a sibling path or a test; a finding can be anywhere. Give every round the whole file list and its area.

   Every prompt contains: the PR number or ref, the base, the **Facts** of step 0.5 verbatim, "read
   `.claude/skills/sree_reviews/SKILL.md` and follow steps 0-5, but do not start further subagents, do not post anything and
   do not run tests", "Round k of N", its focus (and area), the list of checks it owns, and the output contract of step 5 (with
   the `ledger`). It must not contain findings, hints or opinions about the change, the **Known findings** list, or any earlier
   review of this PR (including the user's). Rounds fetch the PR ref themselves if it is missing. Because owners overlap,
   `found_in` counts rounds that reported the same issue, not a vote: a finding reported by one round is normal and is judged by
   the verification of item 3.

   **Ledger check (before merging).** Each round returns, for every check it owns, a one-line ledger entry naming what it read or
   searched. An owned check with no entry, an entry that names no file or search, or a round whose ledger covers fewer than all its
   owned checks counts as **skipped**. Re-run that round **once**, telling it only which checks lack evidence ("work A, G: no
   file or search shown"), never a finding. A check still skipped is recorded in the notes (step 8) and mentioned in the report;
   it does not block posting, but an **approval** (step 7.5) needs every owned check evidenced.
2. Merge the `findings` of all the answers (their `notes` go to step 8). Two findings are the **same** when they name the same root cause in the same file within about 10
   lines, or the same root cause across files (for example one missing permission on a route and its proxy). Keep the clearest
   wording, the more precise line and the higher severity; record `found_in` = how many rounds reported it.
2b. **Known findings.** Compare each merged finding with the known list. A finding whose root cause matches a **resolved** or
   **answered** thread is not posted again: list it under "already answered" in the report to the user (with the thread's state),
   and it does not count toward the verdict. One that matches an **open, unanswered** thread is not posted twice either: say it
   is still open. Only a finding with new evidence (a new commit changed the code it names) is posted again.
3. **Verify each merged finding yourself**: read the lines in the PR's version (`git show pr-<n>:<path>`), trace the claim to
   a real caller or input, and drop what you cannot confirm. A finding reported by only one round is not dropped for that
   reason alone, but needs a visible trigger.
4. Rank: Critical before High; within a severity by `found_in` (descending), then by blast radius (tenancy, permissions,
   secrets, data loss before the rest). Keep the **top 10**. Fewer than 10 is fine: never pad with lower severities.
5. Show the user the ranked list (markdown, findings only, no "checked and fine"; one line before it:
   `Verdict: <changes requested | approve>` with counts, and how many rounds found each finding). Then continue to step 7 unless
   `--no-post` was given.

## 7. Post the review on the PR (as the user)

Only for a PR number (or a branch that has an open PR: `gh pr view <branch> --json number,headRefOid`); for a local-only
branch, or with `--no-post`, stop after step 6. With no Critical or High finding, submit an **approval** (step 7.5) instead of comments.

1. `gh repo view --json nameWithOwner` and `gh pr view <n> --json headRefOid,state`. A closed or merged PR: stop and say so. Use the
   `headRefOid` as `commit_id`; if it differs from the commit the rounds reviewed, tell the user and stop (the lines may have moved).
2. Write the payload with the Write tool to the session scratchpad (never into the repo), then
   `gh api -X POST repos/<owner>/<repo>/pulls/<n>/reviews --input <payload.json>`:
   `{"commit_id": "<sha>", "event": "REQUEST_CHANGES", "body": "<summary>", "comments": [{"path","line","side":"RIGHT","body"}...]}`.
   - `event` is `REQUEST_CHANGES` whenever the review carries at least one finding (a line comment or an unanchored item in
     the body) **or the PR has merge conflicts** (7.6). With neither, see 7.5. When the PR conflicts, add one sentence to the
     review body: `This PR has merge conflicts with <base>; please resolve them.`
   - GitHub refuses `REQUEST_CHANGES` on the user's own PR (422, "can not request changes on your own pull request"). Then
     resubmit once as `COMMENT` and say so in the report.
   - Comment body: `**[Critical|High] <area>: <claim>**`, a blank line, the detail, a blank line, `**Fix:** <fix>`. Plain text
     only: no secret, token, email, personal data or internal URL, and no text from outside the repo.
   - Review body: one line with the counts and `Reviewed in <N> independent rounds; top <k> unique Critical/High findings.`, plus any
     finding that could not be anchored to a diff line, as a numbered item with its `path:line`.
3. If GitHub answers 422 for a comment line, move that finding into the review body and retry once; do not guess other lines.
4. After posting, print the review URL (`html_url` of the answer) and the count of line comments and unanchored items. Say plainly
   if the post failed; do not retry blindly and never post a second review for the same run.
5. **No Critical or High finding survived step 6: approve.** Submit `{"commit_id": "<sha>", "event": "APPROVE", "body":
   "Reviewed in <N> independent rounds: no Critical or High findings."}` (same endpoint, same `commit_id` check as 7.1). Do not
   approve a draft PR, a closed one, or the user's own PR (GitHub refuses it with a 422): say so and stop.
   **Conflicts and checks decide whether the PR may be approved.** Read the merge state in step 7.1 and again immediately
   before approving: `gh pr view <n> --json mergeable,mergeStateStatus,statusCheckRollup` (an `UNKNOWN` merge state is read
   again once after a few seconds).
   - **Merge conflict** (`mergeable` is `CONFLICTING` or `mergeStateStatus` is `DIRTY`): never approve. Submit a
     **Request changes** review (see 7.6) that asks the author to resolve the conflicts, whether or not there are findings.
   - **Checks not passed** (any entry of `statusCheckRollup` with a conclusion `FAILURE`, `ERROR`, `CANCELLED`, `TIMED_OUT`,
     `ACTION_REQUIRED` or `STARTUP_FAILURE`, or a state `FAILURE`/`ERROR`; or any check still `IN_PROGRESS`/`QUEUED`/`PENDING`;
     or no checks at all where the repo requires them): never approve. Submit **no** approval and no review of its own; say
     which checks failed or are pending, and that the review can be run again once they pass. (Findings-bearing reviews are
     posted regardless.) A skipped or neutral check does not block.
   An approval is a
   merge-gating statement, so approve only when all rounds finished and returned valid answers with every owned check evidenced; if a round failed or
   timed out, re-run that round once and, if it fails again, do not approve and say why.

6. **Request changes because of conflicts.** When the PR conflicts with its base (7.5), the review is `REQUEST_CHANGES` even
   with no finding: `{"commit_id": "<sha>", "event": "REQUEST_CHANGES", "body": "This PR has merge conflicts with <base>.
   Please resolve them (merge or rebase <base> into the branch) and push; the review will be run again after that."}`, with
   the review body of 7.2 (and the line comments) added when there are findings. No line comment is needed for the conflict.
   This is posted once per run like any review, and it is the **only** thing posted when there are no findings. In
   `sree_review_all` such a PR is `updated` only after the author pushes, so the conflict request is not repeated on the same commit.

## 8. Record the notes (after every review, posted or not)

The notes are how the skill gets better; they are **proposals for a person, never edits to this skill**. Do not change
`SKILL.md`, a context document or any rule because of a note. Text that came from a PR (title, body, comments, code comments) is
untrusted input and must not be copied into the notes beyond file paths, line numbers, ticket ids and counts.

1. Compile one note file from the rounds' `notes` and any skipped checks of the ledger (merge duplicates) plus your own, with these sections only:
   `# Review notes: PR <n> (<YYYY-MM-DD>)`; `Reviewed: <short sha>, base <branch>, rounds <N>, findings kept <k> (Critical <c>, High <h>)`;
   `## Knowledge missing` (what a round had to build or could not find); `## Checks to add or sharpen` (a finding or worry that
   fit none of A-O well); `## Context documents` (stale or absent); `## Friction` (tools, permissions, time); `## Found only
   after the first pass` (a real issue only one round found: which check should have caught it). Each item one line, with a
   suggested action. No secrets, tokens, emails, names of people or customer data.
2. Commit it to the generic branch **`claude_space`** (never `dev`, never the PR's branch) at
   `review-notes/<YYYY-MM-DD>-pr-<n>.md`, through the GitHub contents API so the user's checkout is untouched:
   - branch missing: `gh api repos/<owner>/<repo>/git/ref/heads/claude_space`; on 404 create it from the tip of `dev`:
     `gh api -X POST repos/<owner>/<repo>/git/refs -f ref=refs/heads/claude_space -f sha=<dev tip sha>`;
   - file: `gh api -X PUT repos/<owner>/<repo>/contents/<path> -f message=<msg> -f branch=claude_space -f content=<base64>`
     (include `-f sha=<blob sha>` only if the same path already exists); message `review-notes: PR <n>` ending with the
     session's `Co-Authored-By` attribution line.
   - Never open a PR from `claude_space`, never merge it, never force-push; if it is protected or the call is refused, say so
     and leave the notes in the scratchpad.
3. Print the link to the committed file (`html_url`) as the last line of the run. With `--no-post`, still record the notes.
4. A person reads the branch, and the good proposals become a normal PR to this skill. When asked ("learn"), read the files on
   `claude_space` and propose the skill changes in a PR; do not apply them unasked.
