# Work units and PR slices (step 4)

The `Plan` subagent (read-only, the session's model) gets the approved brief **and the analyst's report** and returns **work units** and a grouping of them into **PR slices**. Its brief says: the analyst already explored the repo; do not search it again except to check that each owned path exists and that no two units own the same file (cost). If the report lacks something it needs, it says what, and you answer from the report or ask the analyst once more; it does not start a second sweep.

## Work units

- each unit: name, goal, **owned paths** (disjoint from every other unit), tests it must add, the contract it consumes or provides, which units it must wait for, and a **weight**: `mechanical` (docs, test files, renames, boilerplate that copies an existing pattern) or `careful` (anything with authz, tenancy, a migration, audit, a public contract, or new business rules);
- the unit's **install set** (what its worktree must install to run its checks): `js` (when it touches `apps/web-*` or `packages/js`, or runs a `pnpm` script) and the Python project folders it touches or imports (for example `apps/mckesson-onboard-bff-customer`, `packages/python/mckesson-onboard-logging`). Nothing else: an unneeded install is the most expensive part of a unit;
- **shared-first rule:** a change other units build on (database migration, `@mckesson/api-types` or `shared-api` schema, `authz-core`, `audit-core`) is its own unit that runs **first and alone**; the dependent units start after it is merged into its slice's branch;
- at most **3** parallel units; use 4 only when the plan shows four clearly disjoint areas and say why. Fewer when the work is small; one unit is a valid answer (then it is the small-task exit of SKILL.md step 4);
- a final line per unit: how it can be checked without the others.

## PR slices: split into smaller PRs when each piece stands alone

Group the units into the **smallest set of PRs in which every PR is meaningful on its own**. A slice is a PR only if **all** of these hold:

- **It is green alone on `dev`:** it builds, its own tests pass, and it breaks no existing caller (an additive migration, a new schema field nothing yet requires, a new route with its tests, a doc page: yes; a route without its tests, a schema change that breaks a consumer left for the next PR, a renamed field with callers in another PR: no, those belong together);
- **It has one concern** a reviewer can state in one sentence (for example "database: new column and model", "API: the route and its tests", "web: the page", "docs/public"), and a diff a person can review in one sitting (about 400 changed lines is a guide, not a rule);
- **It is not a fragment:** a PR that does nothing visible and exists only to pass a file count is merged into its neighbour.

For each slice the planner gives: title, the units in it, **base** (`dev`, or "depends on slice k"), and one line on why it is mergeable alone. When nothing splits cleanly, it is one PR and says so. Two or more slices multiply review and build cost (each PR is reviewed and watched), so split only for a real gain: a shared-first change that unblocks others, an independent area, or a diff too big to review.

## How slices are opened

The PR build runs only for PRs into `dev`, `main` and `qa-release`, so a PR based on another feature branch would get no checks.

- **Independent slice** (base `dev`): its own branch cut from `dev`, its own PR into `dev`, the full flow of steps 5 to 8.
- **Dependent slice** (base "slice k"): its branch is cut from slice k's branch tip, so it contains that slice's commits, and its PR goes into `dev` as a **draft** whose description starts with *"Depends on <PR link>; until that merges this PR also shows its commits."* It is bound to the CI monitor but not reviewed (the review would repeat the prerequisite's diff). State: `draft-waiting-on:<slice>`.
- **One migration at a time (single Alembic head):** a slice that adds a migration is cut from `dev`'s head, so two independent slices that both add one would leave **two heads** once both merge. At most one independent slice may carry a migration; any other slice with a migration is a dependent slice of the first (it is cut from its branch, so its `down_revision` is the first one's id). A run with several migrations in one slice chains them in the order of the units. Check before every push (`SKILL.md` step 6.1).
- **Branch names:** slice 1 keeps `feat/<WORK_ID>/<short-desc>` (cut in step 2); the others are `feat/<WORK_ID>/<short-desc>-<slice>` (one word: `db`, `api`, `web`, `docs`). Check `git ls-remote --heads origin <name>` for each first, as in step 2.
- **At most 3 slices.** More than that means the ticket should be split into several tickets: say so and ask.
- **Work files:** only slice 1 carries `.claude/work/<WORK_ID>/` while it is open; a slice cut before slice 1 merges carries none of it.

## After the prerequisite merges (also what `--continue` does)

The skill never merges. When the developer has merged the prerequisite:

0. Do this in a worktree (`git worktree add .claude/worktrees/<slice> <branch>`): the main checkout stays on slice 1's branch, where the progress file lives (`work-files.md`).
1. `git fetch origin dev`.
2. `git rebase --onto origin/dev <old prerequisite tip> <branch>`. The repo squash-merges, so a plain rebase would replay the prerequisite's old commits. A conflict: stop, show it, ask.
3. Tell the developer you will push the rebased branch with `--force-with-lease` and wait for a yes to that exact push. Push it, mark the PR ready (`gh pr ready <n>`), update the progress file.
4. Run step 7 on it (CI monitor; the commits of this slice were already reviewed one by one, and the rebase adds none).

If the developer is not there when it merges, the report says this step is waiting (`Phase: waiting-on-merge`) and names `/team_resume-work <WORK_ID>`.

## You check the plan

Owned paths really disjoint (compare the lists), nothing in the brief unowned, no migration in two units, every slice green alone (the checks in that slice's own paths are enough to prove it), and a PR chain with no cycle. Show the developer a short table (slices with units, base and the reason; then units with weight and install set) and get a yes (or changes) before any code is written. The developer can ask for one PR instead.
