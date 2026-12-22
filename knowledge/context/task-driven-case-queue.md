# Task-driven case queue (design, step 1)

Status: built on branch `feat/task-driven-case-queue` (PR 156); see "Built" below. The sales rep question is
still open: until it is decided the Sales AE queue is not narrowed by the runner's list (`REP_ROLES`).

## Goal

`GET /api/queue` (bff-internal) should pick a person's cases from the tasks they hold, the same
rule the workflow runner already applies (`services/mckesson-onboard-workflow-runner/src/app/visibility.py`):

A case is in the caller's queue when it has an open task that is

- assigned to them (`runtime.task.for_user_uid = me`), or
- addressed to one of their roles and unassigned (`for_role` in their roles, `for_user_uid IS NULL`).

Unchanged on top of that: the tenant scope (ADR-0008) comes first; the case owner sees their
cases; a department team lead sees the department's tasks; full-view roles (Onboarding Team Lead,
`portal.admin`, super tenant) see every case in scope; a task assigned to a person is seen only by
that person, the department lead, the case owner and the full-view roles.

## Why

- The queue today is driven by case flags and per-role filters (`tab_cases`, `next_action`,
  `stage`, `allowed_actions` in `app/cases/rules.py`). A new role needs code in five places.
- In DB mode `db_source.py` builds every case with default Credit, GPO and MDM flags
  (`credit.ready`, `gpo.ready`, `mdm.ready` are never set), so those three queues are empty
  outside the mock source. Only the mock fills them.
- The runner already has one visibility module. The queue duplicates the idea with a second,
  different rule set. `TASK_TAB` is a task lookup bolted onto two roles only.

## Where each role's queue comes from today

| Role | Tabs today | Selection today | Task that would replace it |
|---|---|---|---|
| `bd.sales_ae` | start_onboarding, pending | status `ready_for_review` (derived from an open Sales review task with a release answer) and sales rep | the Sales review task (already a task) |
| `onboarding.specialist` | my_queue, all_onboarding, archived | case owner, live | cases they own (owner rule) |
| `onboarding.team_lead` | team_overview, incoming | all live cases; plus `TASK_TAB` cases | full view; no change |
| `credit.specialist` | credit_queue | `credit.ready` and decision `in_review` (mock only) | open task for the role |
| `gpo.specialist` | gpo_queue | `gpo.ready` and not done (mock only) | open task for the role |
| `mdm.specialist` | mdm_queue | `mdm.ready`, not done, `mdm.owner_id == me` (mock only); plus `TASK_TAB` | open task assigned to me |

Roles with no tab today (`<dept>.team_lead`, `<dept>.specialist` for the five departments of
`TASK_0001`) get a queue for free from the task rule.

## Open questions before code

1. **Cases with no open task: exceptional cases** (declined, archived, Sales "Pending", read-only
   watching). Decided so far:
   1. An Onboarding Team Lead always sees every case within their tenant scope, with or without an
      open task (the full-view rule: the permission `case.view_all_in_tenant`, held by the Team Lead and
      `portal.admin` through `VIS_0001`; ADR-0008 scope applies first).

   2. The Onboarding Team Lead assigns a case to an Onboarding Specialist (`POST /api/cases/{id}/assign`,
      sets `runtime.onboarding_case.owner_user_uid`). From then on the Specialist sees the case in
      their queue, and only while they are its owner (a reassignment moves it).
   3. Every other user sees a case only while they hold a task on it (assigned to them, or addressed
      to their role and unassigned).

   Mechanism for 1 and 2, under discussion:
   - Proposed by the product side: an "invisible task" for the Team Lead and one for the assigned
     Specialist (removed on reassignment), created by an event the UI raises on assign/reassign.
   - Recommended instead: no extra task rows. Rule 1 is the full-view rule and rule 2 is the existing
     owner rule (`c.owner_user_uid = me`, in both `visibility.py` and the BFF's `mine`), so the case
     list is "full view OR owner OR visible open task". Reassignment changes `owner_user_uid` in the
     same UPDATE, so nothing can drift and nothing needs the UI to send an event. Reasons: a hidden
     task copies a fact the case already holds (two sources of truth); it would have to be filtered out
     of task lists, counts, SLA clocks, the unassigned-task alert, the outbox and the engine's cancel on
     close; and an event raised by the UI misses any assignment made another way.

   Still to decide (proposed): the sales rep, and "once had a task for my department"
   (`case_condition` already has the last one). More exceptional cases to be added here as they are
   agreed.
2. **Do Credit, GPO and MDM have a task for each queue state in the published workflow?** Check the
   workflow release before switching those roles.
3. **Where the selection lives.** Proposed: one runner endpoint that returns the cases with the
   visible tasks, called by the BFF (it already has `open_tasks(who)` in
   `app/cases/runner_client.py`), so the visibility SQL has one copy.
4. **The `role` query parameter.** Keep it as an optional narrowing for people with several roles;
   it never grants anything (`queue_role` checks it against the caller's roles).
5. **Row fields** (health, SLA, progress, packets, blockers) come from case data, not tasks. Only the
   selection changes; `to_queue_case` stays.

## Side finding

`mckesson_db.models.runtime.Task` has `assigned_to` and no `for_user_uid`, but migration
`WFE_0010` added `for_user_uid` and the runner reads and writes only that column. Fix the model or
document why they differ before the BFF uses it.

## Decision: option A (one visibility rule, no hidden tasks)

Team Lead: full view of their tenant scope. Specialist: the cases they own (`owner_user_uid`, set by
the Team Lead's assign). Everyone else: a case only through a task. No extra task rows.

## Built (step 2, always on: no flag)

- Runner: `GET /cases/visible` (`routes/case_queue.py`, `visibility.visible_cases`): the cases the
  caller may open, each with `reasons` (`full_view`, `owner`, `open_task`, `task_history`). It reuses
  `case_condition` and `task_condition`, so the rule stays in `visibility.py`.
- BFF: `RunnerTasks.visible_cases`, `CaseSource.visible_case_ids` (the mock returns `None`: no task
  rules, every case stays), and the cases are cut to that list by one helper (`cases_for` in
  `routes/queue.py`) used by the queue, the notifications, the case page and the actions, so a case
  hidden from the queue is not reachable by a side door. The list is read page by page (the runner's
  `limit`/`offset`). A runner that is down is a 502/503, an answer it did not mean (401, 404, other
  4xx) is a 502, and only a 403 (the person may not read cases) is no cases: never "every case".
- `bd.sales_ae` is exempt (`REP_ROLES`): its tabs are chosen by the sales rep on the case, which the
  runner's rule does not know, so the Pending tab keeps its cases after the Sales review task is
  answered.
- Credit and GPO queues also list cases with an open task for the role (`TASK_TAB` in `rules.py`).
- Tests: `tests/test_queue.py` (unit), `itests/test_visible_cases.py` (runner, run by the PR build).

## Built (stage 1: visibility from a permission, not role names)

- New code `case.view_all_in_tenant` (migration `VIS_0001`, after `SALES_0001`). Not
  `case.view_cross_team` or `queue.view_team`: Sales, Technology, Customer Success and every
  department team lead hold those and none of them sees every case.
- `Viewer.full` is the super tenant, the local Runner, or a person holding the code
  (`Actor.permissions`, read from the database on each call). `FULL_VIEW_ROLES` no longer decides it
  (it still only keeps those roles out of the "addressed by role alone" list).
- ROLE_0005 (PR 167) must map the code too, or a team lead who gets their permissions from it loses
  the full view (see `access-matrix-notes.md`).
- The migration maps the code to `onboarding.team_lead` and `portal.admin` only where the role
  already holds a permission (ROLE_0001 left some roles holding nothing, and a role that holds
  nothing gets no session: no role gains a sign-in). The local reset script does the same after it
  gives the team lead its matrix permissions.
- The code lives in `mckesson_db.permission_matrix` outside `ACTIONS`/`ROLES` (the grid tests
  compare those exactly), like the codes of `PERM_0001`.
- An administrator can now give the view to another role on the Permissions page, no release.

Not built yet: tabs for the department lead/specialist roles (they have no `StaffRole` value, so
`/api/queue` cannot be asked for them), the Sales "Pending" tab on tasks alone, and the ORM `Task.for_user_uid` fix.

## Plan

1. This note: agree the rule and the open questions.
2. Add the task-driven selection (done, always on); compare per role on the mock and
   DB sources.
3. Switch roles over one at a time (a department role first) and delete each `tab_cases` entry as it
   moves.

## Built (case-owner pool by tenant)

A Team Lead's choice of case owner depends on the assigner's tenant (`mckesson_db.access.owner_pool_tenants`):
PS lead -> specialists of PS; SES lead -> specialists of SES; McKesson lead -> specialists of the
case's tenant plus the McKesson tenant. Applied in the BFF (assignee lists, `assign_owner`), the runner
(task answer with `ask_owner`, `AssignOwner` action) and the owner-release pass (`owner_qualifying_tenants`
keeps a McKesson specialist as owner). `ASSIGN_0001` seeds `ps_onb_tl/spec` and `ses_onb_tl/spec`.
