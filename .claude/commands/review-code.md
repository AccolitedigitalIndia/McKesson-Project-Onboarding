---
description: Review current changes (or a PR) with the project review agents; optional deploy-readiness pass and a fix-and-review loop until only nits are left
argument-hint: "[--full] [--react-only] [--python-only] [--generic-only] [--pr <n>] [--deploy] [--loop]"
---

Review code in this repo using the project's review agents. Arguments: $ARGUMENTS

## Agents

| Agent                   | Scope                                                                                                    |
| ----------------------- | -------------------------------------------------------------------------------------------------------- |
| `react-reviewer`        | `apps/web-*`, `packages/js`, `scripts/codegen` (`.ts`, `.tsx`, `.css`)                                   |
| `python-reviewer`       | `apps/bff-*`, `packages/python`, `services`, `scripts` (`.py`, Alembic migrations)                       |
| `generic-code-reviewer` | Everything changed, language-agnostic: correctness, clarity, security, design (and `infra/`, config, docs) |

## Flags

- `--full`: review the whole codebase, not the diff.
- `--react-only`, `--python-only`, `--generic-only`: run just that agent.
- `--pr <n>`: review a pull request: diff `origin/<base>...HEAD` (`gh pr view <n> --json baseRefName`), `git fetch` first so a stale local ref does not widen the diff.
- `--deploy`: add the deploy-readiness pass (section "Deploy readiness") as one extra `generic-code-reviewer`. It runs **without the flag** whenever the diff touches `infra/`, `.github/`, Helm values or charts, a Dockerfile, a migration or a release script, or adds a setting the service refuses to start without; say in the report that it was added and why.
- `--loop`: after the first report, fix the findings and review again until only nits are left (section "Fix-and-review loop").

## Steps

1. Run `git status --porcelain` and `git diff HEAD --name-only` to find changed files (with `--pr`, diff against the PR base instead). If `--full` is given, review the whole codebase instead of the diff. If there are no changes and no `--full`, say so and stop.
2. Pick agents:
   - Otherwise run `generic-code-reviewer` always, `react-reviewer` only if frontend files changed (or `--full`), and `python-reviewer` only if Python files changed (or `--full`).
   - **A big PR is split by rule, not by feel**: more than 40 files or 3000 changed lines means one reviewer per service or package (python/react reviewers, disjoint paths) plus one for infra, CI and docs, plus the deploy-readiness pass. Never one reviewer for such a PR.
   - **Earlier reviews first** (`--pr`): read the PR's existing reviews and comments (`gh pr view <n> --json reviews,comments`, `gh api repos/{owner}/{repo}/pulls/<n>/comments`, and the issue comment a review links to). Save them to a file and give each reviewer the items in its area: it answers FIXED or STILL OPEN with `file:line` for each, and the report ends with that status list (the only allowed non-finding section). An item the author says is fixed is verified, not trusted.
   - **Split a big diff.** One reviewer per area reads deeper than one reviewer for everything. For a large Python diff launch several `python-reviewer` agents with disjoint scopes (for example one per service plus one for the shared packages/BFF), and give the generic reviewer the cross-cutting scope (contracts between services, docs, hygiene, header trust, deleted files).
3. Launch the chosen agents **in parallel in a single message** with the Agent tool. In each prompt list the changed files in that agent's scope (or state "full codebase review" for `--full`), tell it to follow its own instructions and output format, and to check **tenant isolation** (ADR-0008) on every change: any code that lets a user reach another tenant's data is a Blocker. Also put in every prompt:
   - **Read-only**: do not edit files, do not commit.
   - **Findings only**, grouped Blockers / Should fix / Nits, each with `file:line`, a concrete failure scenario (inputs/state -> wrong result) and, where possible, the fix; paste-ready markdown; **no "checked and fine" section**; a line cap (about 25-50). If nothing is at Should-fix or above it must say "No Blockers or Should-fix" and list the nits.
   - **Do not re-run the full suites** (the author runs them once at the end). Lint, typecheck and targeted tests are fine. Say what it ran; if it ran nothing, say so (a read-only report must not claim green checks).
   - **Databases**: only a throwaway database whose name contains `test`; the password only through an environment variable, never in a file, a command that is logged, or the report; drop it afterwards. Postgres lowercases unquoted names: use lowercase names.
   - **Round 2+ prompts** name what was just fixed and ask the reviewer to verify those fixes and look for bugs the fixes introduced (races, lock order, retry loops, clocks, stale refs, contracts changed by parallel edits), not only to re-read old ground.
   Five further prompts go to one chosen reviewer each, not to every agent:
   - **Description drift** (a `--pr` review, or a loop with an open PR; skip it when there is no PR text): give the reviewer the PR title and body, the commit messages and the changed docs, and ask it to compare every claim (when a job runs, which rule applies, which tests exist, "no route changes", what is out of scope) with the final code, each mismatch with `file:line` and the sentence it contradicts.
   - **Removal and rename sweep** (whenever the diff removes or changes a behaviour, status code, error code, setting, page, route, column or name): the reviewer greps the whole repo for the old name (code, tests, web apps, `api-types`, docs, ADRs, `CLAUDE.md`, READMEs, Helm values and comments, `.env` files) and reports every remaining use, with `file:line`, as dead code, a test that asserts something that no longer happens, or a doc/config that still describes the old behaviour. Do the same for what the PR claims to have updated ("the docs now say ...").
   - **Merge result and base drift** (a branch that carries merges of the base, or is stacked on another PR): review `git diff origin/<base>...HEAD`, not only the PR's own commits, and look for lines that put back something the base removed or renamed (a setting, a flag, a route, a values key), for a file the base edited that the merge reverted, and for another PR's work that the branch now carries (name it, and say what happens if that PR also merges). For every changed environment or values key, grep the code that reads it, refuses it or renames it (a start-up check that raises on a setting is a deploy failure, not a nit).
   - **Required settings and every way to run it** (the diff adds a setting, secret or dependency the service refuses to start without): list every way the service is started (local scripts and skills such as `start_wfc.py`, local k8s manifests, tests and `create_app(settings=...)`, mock modes, Helm values of every environment in the `.conf` files, docs and READMEs) and say which one now fails to boot. Compare with what each environment already has deployed: a release already switched on in QA, an identity or secret that does not exist yet, and the order the pipeline really runs.
   - **Scale and outage** (the generic reviewer, only for background or scheduled tasks, retry loops, and loops over unbounded tables or remote calls; a bounded in-memory loop is not in scope): what happens with 100 times the rows and with the dependency slow or down: how long one pass takes (N calls times timeout times retries), whether it delays other work in the same loop, whether it stops at the first outage. A missing bound or a blocked shared loop is Should-fix; anything else is a Nit. For a shared helper or rule whose behaviour changed, list its callers with `file:line` and say which ones now behave differently.
4. When all agents finish, merge their reports into one summary:
   - Findings grouped Blockers -> Should fix -> Nits, each tagged with the agent that raised it and `file:line`.
   - Duplicate findings merged. **Verify a claim before acting on it** when two reports disagree or it contradicts what you saw (a reviewer can read a stale ref or miss a file); say so when you decline a finding and why.
   - The automated check results (lint, typecheck, tests) from each agent, plus what was NOT run.
   - An overall verdict (approve / approve with changes / request changes).
   - **Decisions that belong to the user** (a design or policy question, an ADR exception, anything touching secrets or cloud resources) are listed separately with a recommendation; do not decide them silently.
5. Without `--loop`: do not edit any files. Offer to fix findings only after presenting the report.

## Deploy readiness (`--deploy`)

A separate `generic-code-reviewer`, read-only (no `az`/`kubectl` that changes state, no secret values), whose only goal is that the whole setup deploys without issues. It must cite `file:line` and the failure at deploy time for each finding. Checklist:

1. **Env vars and secrets**: for every service, compare each setting read in code with the Helm values and chart templates (names, required-ness, secret mappings objectName/envName, in-cluster URLs and ports, per-caller token pairs: the key a caller sends must be an entry of the receiver's token map). Unset `ENVIRONMENT` counts as production; dev-only flags must not be set where the service refuses them.
2. **Build and CI**: new service in `images.json`, the build matrix, path filters, test jobs; Dockerfile (context, shared packages copied, port, user, healthcheck); `EXTRA_RELEASES` of every environment (is the runner deployed anywhere without a service it needs?).
3. **Helm**: run `helm template` for every values combination the env conf files use (dummy `global.registry`/`imageTag`/ingress hosts) and report render errors; ingress paths and rewrites, probes (the paths exist in the app), NetworkPolicy selectors match pod labels, nothing exposed publicly that should sit behind a BFF.
4. **Database**: who creates roles/grants, migration jobs and Alembic head (single head), seeds, who applies releases and with which role; claims such as "revoke the grants" must be doable (do per-service roles and URLs exist?).
5. **Secrets and identity**: Key Vault names in values exist in the documented list; Terraform entries for each environment; service-account and federated-credential names match the chart.
6. **Order and rollback**: what the *pipeline* really does (parallel vs sequential, what `--wait` checks), what happens on the first deploy when a service starts before its dependency, a rollback of an image that refuses new config, and **when the pipeline runs at all** (which branch is deployed: a PR into another branch deploys nothing). The docs and any "do these first" box must be followable in that real order.
7. **Other environments**: what dev has that QA/stage/prod lack, stated plainly in the docs.

## Fix-and-review loop (`--loop`)

Repeat until a review round reports no Blockers and no Should-fix (only nits), then do the one-time finish (step 6). The first report is produced before any fix. The rule "verify a claim before acting on it" applies to the fix step too: read the code for each finding before changing anything:

1. **Fix in parallel with disjoint ownership.** One fork/agent per area (for example runner, user-service + configurator + BFF, web + api-types, infra + docs). Give each the exact findings, the files it owns and the files it must not touch (other forks edit those at the same time), and tell it: no commit/push/branch switch, never touch files that belong to the user, no secrets or cloud changes, unique throwaway database names per fork, one final check run, and a short final report (what changed per finding, test counts, what was not fixed and why).
2. **Cross-fork contracts.** When one fork changes a server rule (status codes, required parameters, allowed values) the client fork must follow: say it in both prompts, and in the next review round have the generic reviewer check client against server again.
3. **Decisions.** A finding that needs a policy decision goes to the user with a recommendation; if the user said to fix everything, apply the recommendation and list it.
4. **Commit between rounds, push only at the end.** After each fix batch make a local commit (explicit file list, never the user's own uncommitted files, secret scan of the diff first) so the next round reviews a clean commit; do NOT push between rounds and do not wait for any build. When a round reports only nits (or nothing), address the cheap nits, commit, and go to step 6; the single push happens at the end of step 6. A red job after that is fixed with a new commit and push. Never force-push, never merge.
5. **Review again** (section Steps, round 2+ prompts) on the new commit, immediately after the local commit, until a round reports no Blockers and no Should-fix. A fix that touched a lock, a retry, a clock or a security rule deserves its own review round.
6. **Finish (once).** Run these in order, one time:
   1. Update the PR body and the changed docs to the code as it is now (skip when there is no PR), so the description-drift check below checks the final text.
   2. **Fresh-eyes round**: one new agent with the step 3 base prompt (read-only, findings only, tenant isolation, line cap), the description-drift prompt, the diff, the PR body, the commit messages, the changed docs and the "Typical findings" list below; no Round 2+ paragraph and no earlier reports (earlier rounds anchor on what was just fixed). A Blocker or Should-fix from it is fixed as in step 1 and verified by a normal round 2+ prompt, not by another fresh-eyes round; then re-check the PR body and docs against those fixes.
   3. With an open PR, post one `gh pr comment` (never the body) with a table: round, findings by "Typical findings" heading, fixed or declined and why, so a later reviewer sees which classes were already covered.
   4. Push once (step 4) and watch the build.
   5. Run **every test suite once** on a quiet machine (one fork can do it): unit and integration tests of all projects, lint, typecheck, `helm template`; re-run a failing suite alone to tell a real failure from a load flake. Report a table suite -> passed / failed / skipped, the checks that could not run, and the open decisions and deploy steps for the user.

Typical findings the reviewers keep catching (brief them to look for these):

- Tenant isolation: a new path that reaches another tenant's data, a `scope=None` default that means "no filter" (make scope a required argument), existence oracles for a leaked service key (404/422 differences), a service key that is more powerful than the user it acts for.
- Authorization: a route with no declaration, a permission cached instead of read per call, a dev bypass that works in a deployed environment (`dev` is deployed).
- Concurrency: a check then act without a lock (two-person rule, orphan reuse), lock order, `SET LOCAL` timeouts that stay on, read-only routes that take write locks, UPDATE row counts ignored.
- Retries: an outage counted as an attempt (or never counted), retries without back-off or cap, the 1 h cap measured from the row's age instead of the first failure, permanent errors for transient statuses (408/425/429).
- Silent drops: `except` that swallows, `.catch(default)` in schemas hiding contract drift, skipped rows in the state used for deciding.
- Periodic work and scale: a step in a shared loop that makes N sequential calls to another service (the loop waits N times the timeout when it is down: stop at the first outage, bound the pass, or run it as its own task), work that grows with the table and has no cap, a shared helper whose rule changed for every caller while the PR says "no behaviour change".
- Security and privacy, auth paths: a protection written for the anonymous steps (masking, "generic" answers) reused on an authenticated step where it switches a refusal off; a check skipped by an early `return` before the lookup (an unset setting makes it fail open); a forwarded header read with `get` instead of all its lines, or trusted with no proxy in front; an existence oracle in a status, body, reference code or timing; a new field on every log line (client address, user agent) that contradicts the PII rule: that is a policy decision for the user, not a nit.
- Check then save: a rule checked and then written in two statements with no lock (a permission removed in between), and a rollback that does not restore the flag it flipped.
- A new call on a sign-in or other anonymous hot path: what it does with the database slow or down (the wait while holding a pool connection, the fallback, what the fallback lets through), whether it is indexed, and whether the endpoint is rate-limited.
- Cross-team gaps: another service can create the state this change now trusts (for example an account row for an address the new rule treats specially): name the service and ask for a decision instead of assuming it is refused.
- Service-to-service trust: a new service whose routes take a bare id with no tenant scope from the caller (a leaked service key then reaches every tenant), no wrong-tenant tests, calls that forward no tenant scope; a unique index across all tenants on a value the sender chooses (an outsider can claim it first and lock the real owner out: key it by tenant or validate the sender).
- Idempotent operations: a re-sent request must find the existing record before any check that can change over time (a workflow later unpublished, a type later disabled), and must report `created` from the service's answer, never a constant.
- Outage classification lost in translation: a client error type turned into a generic exception, so the retry logic no longer sees an outage and counts it as an attempt (a service down for minutes then dead-letters the step); a status in the transient list of one module missing from another's.
- Linking and promoting records: an existing person or tenant matched by email or code from an unverified sender (adopted into another customer, or left a tenant with no primary because only one branch promotes).
- A migration or release script that fixes data for one layout only: test the old layout, the new one, a re-run and the downgrade; a frozen script must not be edited after it was applied elsewhere.
- Description drift: a PR body, README or doc that still describes an earlier design (a trigger, a tenancy rule, a test list) after the review rounds changed the code.
- Frontend: query keys without the person's identity, module-level mutable state, timers that outlive the page, 401 not sent to sign-in, dedupe keys reused after an unknown outcome, `key={index}` on editable lists, `window.confirm` for destructive actions.
- Docs and infra: a step that cannot be done in the order written, a claim the pipeline does not implement, a revoke/grant step that needs roles that do not exist, stale names after a rename.
