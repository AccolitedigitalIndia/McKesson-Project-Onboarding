# Workflow, deploy and impact checks (I, J, M, N, O)

Reference for `sree_reviews`. A round reads the checks it owns (SKILL.md step 6) from this file before it starts them.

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
- A secret or resource the pod mounts but nothing creates (a Key Vault secret mounted by a values file with no pipeline step to
  create it): a missing one leaves the pod in `ContainerCreating` and the whole API down. A manual prerequisite with no
  pipeline guard is a deploy risk (see `knowledge/context/lessons-learned.md`).
- Something that must exist before the code ships (a vault secret, an identity and its role, a Terraform apply, a database
  migration, a Temporal search attribute) has an automated step in the pipeline or a documented one, in the right order.
- Rolling-deploy compatibility: old and new pods run side by side, so a migration must work with the previous release's code,
  and an API change must not break the previous UI/BFF build. A migration that cannot be undone is called out.
- A new service or image is in `images.json`, the rollout check, the network policies and the identity/Terraform lists; the
  chart renders for every environment (`releases.sh <env> render`); connection pools and replica counts respect the database
  connection limit of the environment (dev and QA run a small server).
- For every path, build argument or setting the PR deletes, moves or renames: `git grep -n -F` it over the **whole** repo at the PR's ref, not only your
  area (Dockerfiles, `infra/docker/*.conf`, compose, Helm, workflows, scripts). A build or serve step that still names it is a finding.
- Azure or cluster changes made by hand are mirrored in `infra/terraform`.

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
- **Deleted files and revisions**: a PR that deletes a file existing at the merge base and on `dev`, or a revision another
  revision depends on, is Critical.
- **Workflow versions**: compare any `version_no` the PR builds, and any seed SQL or `itests/db` script it touches, with the `WFR_*`
  revisions on the current `dev` tip; read those scripts line by line.
- **Promotion**: a change that is correct in dev but depends on data, a seed or a workflow release that QA lacks
  (`APPLY_WORKFLOW_RELEASES`, `PWLOGIN_*`, `ASSIGN_0001` apply in dev/QA/local only; production differs on purpose).
- State the verdict per environment: "dev: <passes | breaks at step X because Y>", "QA: ...". A breakage is Critical.
