# Pull request quality gates (MPL-428)

A pull request into `dev` or `main` cannot merge until its checks pass and a reviewer approves. The checks are
GitHub Actions jobs; the rule that makes them mandatory is a GitHub **ruleset**, which only a repository admin can
create (it is a setting, not code).

## The checks

| Check name (as GitHub shows it) | Workflow | What it proves |
| --- | --- | --- |
| `pnpm verify` | `ci.yml` | lint, typecheck, unit tests, migration tests, JS and Python builds |
| `image web-customer`, `image bff-customer`, `image db-migrate`, `image user-service`, `image invitation-service` | `ci.yml` | every Docker image still builds (not pushed) |
| `CodeQL (javascript-typescript)`, `CodeQL (python)` | `ci.yml` | static analysis found no new alert |
| `dependency review` | `ci.yml` | the PR adds no dependency with a known high or critical vulnerability |
| `fmt, validate, test, tflint` | `terraform-plan.yml` | only on PRs that touch `infra/terraform` |

A required check that is **skipped passes**, so path-filtered checks (the Terraform one) are safe to require.

## 1. Turn the security scans on (repository admin)

CodeQL and dependency review run only when the repository variable `SECURITY_SCAN_ENABLED` is `true`. They are off
by default because **on a private repository they need GitHub Advanced Security**, and without it they fail the
pull request for a reason unrelated to the code.

1. Repository **Settings > Advanced Security** (or **Settings > Code security**). If *GitHub Advanced Security* /
   *Code scanning* shows an enable button, click it. If it only shows an upgrade prompt, the organisation's plan does
   not include it: stop here (the checks stay skipped) and decide on the license with whoever owns the GitHub plan.
2. Same page: turn on **Dependency graph** (needed by dependency review) and **Dependabot alerts**.
3. **Settings > Secrets and variables > Actions > Variables > New repository variable**: `SECURITY_SCAN_ENABLED` =
   `true`.
4. Open any pull request. `CodeQL (...)` and `dependency review` now run. Fix or dismiss what they report
   (**Security > Code scanning**).

## 2. The ruleset, with approvals (repository admin)

**This is a prerequisite for turning on any deploy** (`DEPLOY_<ENV>_ENABLED`). The deploy identities trust the `dev`
branch, not a person: whatever reaches `dev` can deploy dev, and a manual `deploy` run (QA) does not run CI first.
The ruleset is what keeps unreviewed or red commits off `dev` ([build-deploy-pipeline.md](build-deploy-pipeline.md),
"Why each environment trusts only one branch").

**Settings > Rules > Rulesets > New ruleset > New branch ruleset.** Make one for `dev` now and one for `main`
before stage or prod exists (or one ruleset whose target lists both).

| Setting | Value |
| --- | --- |
| Ruleset name | `protect-dev` (and `protect-main`) |
| Enforcement status | **Active** (not "Evaluate": that only logs) |
| Target branches | Add target > Include by pattern: `dev` (and `main`) |
| Restrict deletions | on |
| Block force pushes | on |
| Require a pull request before merging | on |
| Required approvals | **1** (for `main`, consider 2) |
| Dismiss stale pull request approvals when new commits are pushed | **on** |
| Require review from Code Owners | on, once `.github/CODEOWNERS` is filled in (below) |
| Require approval of the most recent reviewable push | on (the last pusher cannot approve their own change) |
| Require status checks to pass | on; add every check in the table above |
| Require branches to be up to date before merging | on (optional: safer, but each merge forces the next PR to update) |

A check appears in the picker only after it has **run at least once** on the repository, so open this PR first,
let the checks finish, then create the ruleset. Do step 1 before the ruleset if you can: until
`SECURITY_SCAN_ENABLED` is `true` the security checks only report as skipped, which counts as passing, so the
ruleset would require them without actually checking anything.

**If the page says the ruleset "won't be enforced"** (private repository on a plan without rulesets), none of this
blocks anything: anyone with write access can still push to `dev`. That needs the GitHub Team plan or higher.

## 3. CODEOWNERS (anyone with write access can edit; the ruleset above enforces it)

`.github/CODEOWNERS` is a commented template: the owners' GitHub usernames are not in the repository, so no rule is
active yet.

1. Decide who reviews what (the file follows the lanes in `CLAUDE.md`).
2. Edit `.github/CODEOWNERS` on a branch: replace each `@owner-...` with a real username or
   `@AccolitedigitalIndia/<team-slug>` and uncomment the lines. Everyone named needs **write** access, or the line
   is ignored.
3. Merge it. Open the file on GitHub: it shows **Valid**, or lists the broken lines.
4. In the ruleset, turn on **Require review from Code Owners**.

## 4. Evidence for MPL-428

After steps 1 to 3, with the ruleset active, record the results in the ticket:

1. **Failing check blocks the merge.** On a throwaway branch, break something small (a lint error in a `.ts` file, or
   a failing assertion). Open a PR into `dev`. Confirm: the `pnpm verify` check is red and the **Merge** button is
   disabled ("Required statuses must pass"). Screenshot it.
2. **Fixed, still needs approval.** Push the fix. Confirm the checks go green and the merge is still blocked with
   "At least 1 approving review is required". Screenshot it.
3. **Approval unlocks it.** Have a reviewer (not the author) approve; the merge button enables. Then push another
   commit and confirm the approval is dismissed (stale approvals), which needs a new approval.
4. **Direct push refused.** `git push origin HEAD:dev` from a local checkout is rejected by the ruleset.
5. Close the throwaway PR without merging. Attach: the ruleset's settings (screenshot or `gh api
   repos/AccolitedigitalIndia/McKesson-Project-Onboarding/rulesets`), the screenshots, and the links to the PR runs.

## Later

- For `main`: the same ruleset, plus the stage and prod identities trusting only `refs/heads/main`
  ([build-deploy-pipeline.md](build-deploy-pipeline.md), "Why each environment trusts only one branch").
- Secret scanning and push protection (Settings > Advanced Security) catch committed credentials: worth turning on
  with the scans above if the license allows.
