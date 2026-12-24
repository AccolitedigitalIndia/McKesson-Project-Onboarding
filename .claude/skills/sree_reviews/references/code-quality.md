# Code quality, docs, tests, hygiene and UI checks (A, B, C, D, G, K, L)

Reference for `sree_reviews`. A round reads the checks it owns (SKILL.md step 6) from this file before it starts them.

### A. Code quality
- Typing, error handling, async misuse, dead code, duplicated logic that a shared helper already covers, names that lie, a
  function doing two jobs, magic values that exist in `@mckesson/api-types` / shared Pydantic models.
- Repo conventions from `CLAUDE.md`: logger from `mckesson_logging` (no `print`, no raw `logging`), event names
  `snake_case` noun + past-tense verb, `category`/`outcome` from the closed lists, no silent `except`, no catch-`Exception`-to-500,
  no PII/PHI/credentials/bodies in logs, `@audited` on every new route that changes a value or status, tests in `tests/` or
  `itests/` as the testing standard says, TanStack Query/Router/Form (no raw `fetch` in components), strict TypeScript.
- A new migration: unique revision id that is not a plain number (a ticket or workstream prefix, or the team format `DDMMYY_<SPRINT>_<TICKET>`, with `_2`, `_3` for a second one the same day) and has no `-`, `@`, `+` or `:` (Alembic refuses it; the Facts flag it), a single Alembic head, `down_revision` is the head on the base branch, no
  import of application code in the file (a frozen snapshot).
- Skip what ruff, prettier or mypy already enforce.

### B. Design docs
- Compare the change with the ADRs, `knowledge/`, `docs/` and the READMEs listed in `references/standards.md`. Report: a rule the change breaks
  (quote the sentence and the file), a documented default or status code the change alters without updating the doc, a
  design decision re-opened silently, a "not yet built" item built or a built item removed without the doc following.
- A service that gains a second caller, or a table another service starts to read, while CLAUDE.md or a README says "only caller" /
  "owned by": the caller list and schema-ownership sentences are updated in the same PR.
- Grep outside the diff for statements the change makes stale (CLAUDE.md, READMEs, test names and titles, Helm values comments).
- **Every markdown file, not only the ones in the table of `references/standards.md`**: for each role name, permission code, route path, env var,
  status code, migration id or event key the change adds, removes or alters, `git grep -n` it in all `*.md` files of the base
  (`CLAUDE.md`, `README.md`s, `knowledge/`, `docs/`, `PROGRESS.md`) and read each hit. A sentence the change makes false is a
  finding (quote it with its file and line); an MD file that states the new behaviour wrongly or not at all in a place that
  should is one too.

- **The published docs (`docs/public/`)**: the pages there (component diagrams, user flows, the workflow engine pages, the ER diagram
  and data model, `README.md`) are what clients, product, dev and QA read to agree on how the system works. Decide, for every
  change, whether one of them describes what the change touches: a service, route, role or permission, a screen or sign-in step, a
  workflow step, rule, fact or task type, a table, column or schema, the deployment. Then check the PR edits that page too. A PR that
  changes that behaviour and leaves the page unchanged is a finding (name the page and the sentence, diagram box or table row that is now wrong or
  missing, and say it must change in the same PR); a PR that adds a service, table or user-visible flow no page covers is a finding
  when a page of that family exists (`1.Overall` for components, `2.User_Flows`, `3.Workflow_Engine`, `4.Database_And_Models`). Use
  the "Markdown lines" part of the Facts, which also lists `docs/public` HTML lines, as the starting point and `grep -n` the
  rest by hand (a page is often one very long line: use `grep -o` with context). A change that touches only tests, comments or
  internals no page mentions needs no page edit: say nothing.
  The Facts also carry a **Published-docs impact** report (`sree_upd_docs`'s `docs_impact.py`, run against the PR's own pages): read every page it
  lists as naming something the PR removed or changed, and every data-model page it says lacks a column or table the PR adds (a changed
  column or table that `1.ER_Diagram.html` and `2.Data_Model.html` do not show is a finding: name the table and the column). Two false
  positives to rule out first: a column a migration both adds (its downgrade) and drops, and a setting removed from one file but still read in
  another.

### C. Edge-case bugs
For every changed function, route and query, walk these and report the ones that can really happen:
- Off-by-one and boundary errors (`<` vs `<=`, a slice or page end, an inclusive range), a wrong operator
  (`and`/`or`, `==`/`is`, `!=` on a nullable value), an error path that is not handled.
- Null/empty/missing input, an empty list, a single item, a very large list, duplicates, unicode and whitespace, a date or
  number at its boundary, an invalid enum, an id that does not exist.
- State: a retry, a repeated call (idempotence), two callers at once (race, lost update, double submit), a call in the wrong
  status, a half-finished operation (what is committed when the second step fails), a disabled/deleted/revoked actor.
- A cache or settings reader that serves defaults before it has ever read the real value, on a decision input (fail-open).
- A list read through a limit or page size (a hidden default included) and then filtered or counted in memory: it must be paged to
  the end, or the filter pushed to the source.
- Failure of a dependency (timeout, 4xx/5xx, malformed answer): is a degraded "empty" read ever used by a write or an access
  decision? Is a 5xx turned into a 404 or an allow? Is the error shown to the user with its reference?
- SQL: a join that multiplies rows, an `OR` that widens a filter, a missing `NULL` case (`!=` with a nullable column),
  pagination without a stable order, `FOR UPDATE`/`FOR SHARE` lock order, an N+1 per request, a full-tenant scan on a by-id route.
- Resources: a connection, file, httpx client, lock or task that is not closed on every path (including an exception);
  an N+1 query or call per item; a loop, retry, recursion or page walk with no bound; a list or cache that grows without limit.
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
- **Behavior change**: a changed return type or shape, a function whose callers (grep every one) now get something different,
  a renamed or removed field, a schema or API change that is not backward compatible.

### G. Test adequacy
- Every new behaviour, branch, error status, edge case from check C, permission rule from F and tenant rule from E has a
  test in the right place (`tests/` unit, `itests/` integration, `testing/` helpers, see `docs/testing-standard.md`); a test that
  opens a database is in `itests/`.
- The test would fail without the change (an assertion on a value the old code also returned proves nothing, or a bound
  like `<=` that an empty result also satisfies: a test that cannot fail); mocks are not
  so wide that the real code path is never run; a fixture does not hide the tenant or role under test; no test that only
  passes because of ordering, time, or data left by another test.
- A changed behaviour whose old test was edited to pass: is the old assertion still meaningful? A deleted test: why?
- A migration that changes role-permission mappings breaks tests that compare or count them. In `packages/python/mckesson-onboard-db/itests/` always read
  `test_roles_at_head.py` (every role's set), `test_access.py`, `test_permission_matrix.py` and `test_role_0001.py` (counts the mappings of the other
  roles); then `git grep -l -F -e "<role key>" -e "<permission code>" pr-<n> -- '*test*.py'` for each role and code the migration maps, and say for each
  file that asserts a set or a count whether it still holds.
- A migration has a test (head, revision chain, upgrade and downgrade where the repo tests them); a new frontend component
  with logic has a unit test.

### K. PR hygiene
- The PR has a ticket id in the title, a description that matches the diff (no claim the code does not meet, no change the
  description does not mention), and a testing section that says what was actually run.
- Compare the description with the **deleted-file list** (`git diff --name-status <merge-base> pr-<n> | grep ^D`): a PR that says
  "Case Details only" but deletes files, or arrives as a revert of dev merges, is a finding. Read every deleted file (SKILL.md step 1).
- A description that says files were **moved**: check it with `git diff -M --name-status <merge-base> pr-<n>` (`R` is a move, `D` a deletion),
  against the latest commit: a later commit can make an earlier sentence false.
- Compare a changed `visibility.py` with `knowledge/context/visibility-matrix.md` line by line.
- Scope: unrelated changes, drive-by refactors, reformatted files, generated or local files (`.env`, logs, lock-file churn,
  `.terraform.lock.hcl`), commented-out code and leftover debug code mixed into the change.
- One logical change per PR; a migration or release that other branches depend on is called out; a doc, ADR or CLAUDE.md the
  change makes stale is updated in the same PR.
- **Published docs naming** (`docs/public/`, served at `/public-docs`): every folder and every `.html` file name uses `_` between
  words, never a space, a hyphen or camelCase (`Invitation_And_Login_Flow.html`, not `InvitationAndLoginFlow.html`,
  `Password-reset-and-account-recovery.html` or `dev-qa-password-login-design.html`); each word starts with an upper-case letter
  (`Roles_And_Permissions.html`); a numeric prefix is `<n>.` (`3.Workflow_Engine`, `2.How_A_Case_Runs.html`); acronyms stay upper case
  (`4.Facts_Steps_And_Rules.html`). A new or renamed file that breaks this is a finding. A rename must also update every link to it
  (`docs/public/README.md`, sibling pages, tests of the public-docs route); a stale link is a finding.
- **Published docs content**: a page in `docs/public/` has no tab, link or text that points at a tab or page that is not there
  (a removed tab leaves no button, panel, hash handler or "see the X tab" sentence behind); an item parked for later goes to
  `docs/TODO/`, not into the published set.

### L. UI quality
- Accessibility: every control reachable and usable by keyboard, a visible focus state, labels and `aria` on inputs and icon
  buttons, error messages tied to their field, contrast from the design tokens, no information carried by colour alone,
  headings and landmarks in order, modals trap and restore focus.
- States: loading, empty, error (with the reference) and no-permission are all handled; double-submit is prevented; a long list
  paginates; text does not overflow at narrow widths; copy is consistent with neighbouring screens.
- Uses the shared components and design tokens (`@mckesson/ui`, `design-tokens`) instead of one-off styles; no `console.*`
  logging; TanStack Query for server state; forms through TanStack Form with the Zod schema from `@mckesson/api-types`.
