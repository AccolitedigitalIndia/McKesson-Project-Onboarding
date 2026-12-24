# Command Center case data

Author: Mehzabeen Malik

The My Queue dashboards read onboarding cases through one seam, `CaseSource` (`source.py`). Today
there are two: `MockCaseSource` (`mock_source.py`, the fixture `mock_cases.json`, held in memory)
and `DbCaseSource` (`db_source.py`, the database, selected with `CASE_SOURCE=db`, as in dev and QA).
Both implement the same Protocol. `cases(scope)` takes the caller's tenant scope and returns only
the cases that scope allows; the other methods take a case id and trust that the caller found the
case through that list first. On this branch the database source opens the Case Details page from
the queue row, shows no tasks and refuses every action with `not_supported` (the routes answer 501);
the mock source does the whole page. An action route's refusal is one mapping: a changed state 409,
a refusal of who (`not_your_case`) 403, `not_supported` 501, the engine's own 422.

## What is real and what is mock

| Piece                                             | Today                                                                            | Where                                             |
| ------------------------------------------------- | -------------------------------------------------------------------------------- | ------------------------------------------------- |
| Who is signed in, and their roles and permissions | Real: session, `onboard.user`, `user_group`, the permission matrix               | `app/authz_wiring.py`, `app/deps.py`              |
| Which dashboard a role lands on                   | Real: decided from `GET /api/access`                                             | `apps/web-internal/src/features/queue/landing.ts` |
| Which cases a role sees, next action, actions     | Real rules, over whatever the source returns                                     | `rules.py`                                        |
| The cases, staff workloads, incoming practices    | **Mock**                                                                         | `mock_source.py`, `mock_cases.json`               |
| What a role sees on Case Details                  | Real rules, over whatever the source returns                                     | `detail.py`                                       |
| A case's contacts, activity and Salesforce links  | **Mock**: contacts from `mock_case_details.json`, activity derived               | `mock_source.py` (`case_extras`)                  |
| Assign owner, release                             | **Mock**: changes the in-memory copy, lost on restart                            | `mock_source.py`                                  |
| Which tasks a role sees, and what it may do       | Real rules, over whatever the source returns                                     | `tasks.py`                                        |
| Workflow tasks of steps 1 and 2                   | **Mock, engine-shaped**: the release's definitions, raised from the case's state | `mock_tasks.py`                                   |
| Which notifications a person has read             | **In memory**, per signed-in user, lost on restart                               | `NotificationReadStore` in `notifications.py`     |
| The sign-in itself, with the local mock sign-in   | **Mock** staff held in memory (`SIGNIN_GATEWAY=mock`, local only)                | `app/mock/users.py`, `app/mock/federation.py`     |

## Who sees which tab

A queue route needs `queue.view_own`. A tab that lists cases beyond the caller's own work
("All Onboarding", "Team Overview", "Incoming") also needs `queue.view_team` or
`case.view_cross_team`, read from the database on that call (`BROAD_TABS` in `rules.py`). The
role alone does not open it: a tab the caller may not see is not sent, and its cases do not
exist for them (404 on an action). In the proposed matrix the Onboarding Specialist holds
neither code, so they get "My Queue" and "Archived" only until the matrix gives them one.

## Which tenant's cases

Tenancy (ADR-0008): every case, incoming practice and staff record carries the internal tenant
it belongs to (`tenant_uid`). The routes keep only the records the caller's tenants allow
(`in_scope` in `routes/queue.py`, the shared `tenant_scope` rule) before any role rule or action
sees them, so a case in another tenant does not exist for the caller (404) whatever their role.
A member of the super tenant sees every tenant's; someone with no tenant sees nothing. A case
can only be assigned to a specialist in the tenant that owns it (a McKesson Team Lead may also pick one of the McKesson tenant: `owner_pool_tenants`).

In the mock everything belongs to Provider Solutions, which owns the cases of phase 1 (a
fixture record may say `"tenant": "SES"`), and the mock sign-in staff work in Provider
Solutions. A real source must set `tenant_uid` from the case system.

## Who may take an action

Each dashboard action needs its own code (`ACTION_PERMISSION` in `rules.py`; the routes declare
the same codes): assigning an owner `task.reassign`, "Start onboarding" `case.release` (seeded by
migration `CCD_0002`) as well as `queue.view_own`. An action whose code the caller does not hold
is not offered on the dashboard, and calling its route is a 403. The role rules then decide which
case it applies to.

Today the role that takes each action is fixed here (`ACTION_ROLE`): the Onboarding Team Lead
assigns an owner, Sales / Account Manager starts onboarding. This is a stand-in. In the workflow
design a task's role is set in the configurator, so the role is configuration, not code: when the
engine-backed case source replaces the mock, `ACTION_ROLE` and the holders of these codes should
come from the task's role.

What the workflow design (WF v2.1, the Flow v2.1 tab of the playback page, `docs/public/3.Workflow_Engine/0.Step_By_Step_Playback_For_All_Teams.html`) settles, and these rules follow:

- **Starting onboarding** puts the case In Progress at once and invites the customer in the same
  step. Assigning an owner happens alongside and nothing waits for it: the released case waits on
  the customer activating the invitation, and the Team Lead sees it as unassigned. There is no
  "not started" status after the release.
- **Enrichment differences do not block the release.** Sales sees them highlighted (the Issues to
  review column, `release_issue_count`) and decides.
- **Credit's SLA clock stops** while Credit waits on Onboarding for more information: in Credit's
  queue the case shows "SLA paused" and is not counted as late (`rules.sla_paused`).
- **MDM work is assigned automatically** to the designated MDM person (pilot), as is the work of
  Credit, GPO, Technology and Customer Success. Nobody picks it up, so the MDM queue holds only
  the cases assigned to the caller (`mdm.owner_id`), and MDM has no dashboard action.
- **A staff member who loses access gives their open cases back** (AC8). In the real workflow
  runner (not this mock), the inbox bridge (at start and then every 30 s) clears the owner of
  every open case whose owner is disabled, has no active role, or is no longer a member of the
  case's tenant or, for a McKesson-tenant owner, of the McKesson tenant (the user-service's staff check, the rule the assign task applies too)
  (`services/mckesson-onboard-workflow-runner/src/app/runtime/owner_release.py`). An unowned case
  is the Team Lead's, as above. The mock's `reassigned` flag and its notification are still mock:
  nothing in the runner records "reassigned because the owner left" yet.

## Case Details

`GET /api/cases/{id}?role=` (`app/routes/cases.py`) returns one case for the role it is opened in.
A case exists for a role only if it is in one of that role's tabs (`rules.visible_cases`, the
same rule as the dashboard), so Credit, GPO and MDM can open a case only once it is ready for
them; anything else is a 404. With no role named, the case opens in the first of the caller's
roles that may see it.

`detail.py` then decides what the role sees: needs attention, progress by function coloured for
the viewer, handoff milestones (all three functions for Onboarding, their own for a function
role, none for Sales), the customer's people (not for function roles), dates, records and recent
activity. A part a role does not get is left out of the response. The primary contact carries
an email address and a phone number for the rail's Email and Call buttons (`mailto:` and `tel:`
links: nothing is sent from OnBoard); they go only to the roles that see the customer's people
and are never logged. The mock makes them up on a reserved `.example` domain and a 555-01xx
number. Built so far: the Overview, the Tasks of the workflow's steps 1 and 2, and Sales' Review
& release. The other sections of the prototype (Documents, the function views, Activity, Data
verification, resolving issues) and the tasks of the later steps are not here yet.

Guards every case route shares (`tests/test_case_guards.py`):

- **Tenant.** `_open_case` scopes the cases to the caller's tenants before any rule sees them, so
  a case of another tenant is a 404 on every route, reads and writes alike.
- **The view permission.** Every route returns what the page shows, so `_open_case` asks for
  `queue.view_own` as well as the code the route declares: an action's code alone opens no case.
- **Checked again with the change.** The source checks a task's and a case's state again, under
  its lock, with every answer (`task_not_open`, `not_live`). A real source must do the same in
  its transaction.
- **A case opens through a tab or a task.** A role opens the cases of its dashboard tabs. The
  Team Lead and the function roles also open a case that has, or once had, a task for the role,
  inside their tenants (the workflow runner's rule). An Onboarding Specialist and Sales do not.
- **A release needs the open Sales review.** "Start onboarding" is the review task's answer, so
  a case with something before the review (a missing mandatory field, a failed lookup) or one
  cancelled at the review is refused (`review_not_open`, `not_live`). The case page offers it
  only while the review is open (`release_withheld` in `tasks.py`), and a cancelled case leaves
  Sales' dashboard. The review itself stays on
  record after the release; what Sales wrote about a setting stays with the review, not in the
  case's history.
- **The database source** (`CASE_SOURCE=db`) opens the page with what the queue row gives (no
  contacts, history or review table yet) and works the tasks through the workflow runner, as the
  signed-in person (`runner_client.py`, `acting.py`). A live case with an open Sales review task
  (answers include `command_center.case.released`) is `ready_for_review`: Sales finds it under
  Start Onboarding and "Start onboarding" answers that task with its release (a case with no known
  rep is every Sales AE's of its tenant; after the release the releaser keeps it in Active). The
  settle-difference and change-setting actions of the review are still `not_supported`. The
  invitation is answered by the system on a laptop (`dev-start.ps1` sets `INVITATION_AUTO_APPROVE`
  on the runner). Deployed dev and QA still raise the human invitation task: set the flag in their
  runner values to change that (it is refused outside local, dev and QA).
- **Nothing a person writes is logged.** Notes, reasons and values never reach a log line,
  taken or refused.
- **One copy of each rule.** `rules.py` owns "closed case" (`is_closed`), the Onboarding roles,
  the role-to-function map and "returned by Credit"; the page modules import them.

A real source implements `case_extras(case_id)`: the customer's people, the activity history
(newest first) and the system-of-record links with their URLs (the mock makes up addresses on a
reserved `.example` domain). The page links a record only when its address is http(s); anything
else is shown as text.

## Tasks

`GET /api/cases/{id}/tasks` returns the tasks of one case; `POST
/api/cases/{id}/tasks/{task_id}/answer` answers one
(`app/routes/cases.py`). Neither takes a role (a `?role=` is accepted and ignored): the case opens
for every role of the caller that may see it, and the tasks are those of all of them together.
Which tasks a role sees and what it may do with each is `tasks.py`; the page counts the open ones
in its navigation (`openTasks` on the case) over the same roles. A person who holds several
roles sees what any one of them sees, may answer a task of any role they hold, and gets a
read-only page only when it is read-only in every one of those roles (a closed case, or a case
another specialist owns). The "tasks of this team only" label names a function only when all the
person's roles share it.

| Role                   | Sees                                                 |
| ---------------------- | ---------------------------------------------------- |
| Specialist / Team Lead | every team's tasks                                   |
| Sales                  | its own: the engine's step 1 tasks for `bd.sales_ae` |
| Credit / GPO / MDM     | its own function's                                   |

Sales has no Tasks page in the Case Details prototype. The engine gives Sales tasks of its own
(the review, missing mandatory data), so it has one here.

### Steps 1 and 2: built as the engine builds them

The workflow engine's published release (`onboarding_v2` version 2, flow v2.1, migration WFR_0002,
`packages/python/mckesson-onboard-db/migrations/releases/onboarding_v2_2/100_workflow_v2.sql`)
builds every step. `mock_tasks.py` copies the `create_task` definitions of steps 1 and 2, word
for word: title, role key (`sales.account_manager` read as `bd.sales_ae`, as the engine's `RENAMED_ROLES`
does), answers, the event each answer raises, what each asks for (a note, values, an owner and the
role the owner must hold) and the open questions. Answering works as the runner's
`POST /tasks/{id}/approve` does, with the same refusals (`unknown_answer`, `note_required`,
`owner_required`, `owner_not_allowed`, `answer_needs_value`, `task_not_open`; the Command Center
adds `not_live`, a 409, when the case closed in the meantime):

| Step | Task                                   | Role       | Answers and their events                                                                   |
| ---- | -------------------------------------- | ---------- | ------------------------------------------------------------------------------------------ |
| S01  | Mandatory fields are missing           | Sales      | corrected (`customer_data.corrected`, 5 values), override (note)                           |
| S01  | LexisNexis / HIBCC / NPI lookup failed | Team Lead  | retry (`onboard.setup.restarted`), ignore (`adapters.lookup.responded`)                    |
| S01  | Sales review                           | Sales      | release (`case.released`), rerun (`customer_data.corrected`), cancel (note, ends the case) |
| S02  | 48 hours, no sign-in                   | Specialist | contacted (no event)                                                                       |
| S02  | The invitation call failed             | Specialist | retry (`invitation.resend_requested`), terminate (note, ends the case)                     |
| S02  | 72 hours: invitation locked out        | Specialist | resend (`invitation.resend_requested`), terminate (note, ends the case)                    |
| S02  | Assign the case                        | Team Lead  | assign (`case.assigned`, an Onboarding Specialist of the case's tenant, or of the McKesson tenant for a McKesson lead)                    |
| S02  | Create the shell account in SAP        | MDM        | created (`shell_account.created`)                                                          |

Not mocked:

- S02 "The invitation bounced" (the mock has no bounce).
- Steps 3 to 7 (the customer's intake, the documents, the team reviews, the order block and the
  first order): not built here yet.

Where the mock is simpler than the engine:

- **Values are checked, then dropped.** "Fields corrected" must give its five values, but the mock
  keeps no customer data to write them to; "Ignore and continue" does not send the lookup's
  `event_status` and values.
- **One invitation task at a time.** The 48 hour and the 72 hour task cannot both be open: the
  mock raises one from the invitation's state, the engine raises each from its own timer.
- **Terminating a case** archives it, so its open tasks are no longer raised or answerable; the
  engine cancels them (status `cancelled`), which the mock does not record.

The mock has no engine to keep facts, so it raises each task from the case's state
(`raised_tasks`, with a table of what raises which) and a few facts of its own
(`engineFacts` in `mock_case_details.json`: c14 has a missing mandatory field and an NPI lookup
that fails once). An answer then does to the mock case what the event would: a release puts the
case In Progress and raises step 2, an assignment sets the owner, a cancel or terminate archives
the case as `cancelled` (the engine's `terminated_by_person`), a resend sends the invitation
again, "run the lookups again" raises a new review. The dashboard's "Start onboarding" answers
the review task too, when it is open (the review is found before the release, then recorded).

### Who may act

Answering needs one of the codes the runner's proxy asks for on an approve
(`ACT_PERMISSIONS` in `app/routes/workflow.py`: `document.review`, `signoff.business_unit`,
`task.reassign`, `validation.override`; pending product confirmation there too). Then:

- a task is answered by the role it is for, opened in that role, on a case that is not
  read-only (closed, or another specialist's);
- an answer that does what a dashboard action does also needs that action's code
  (`EVENT_PERMISSION` in `tasks.py`): a release `case.release`, as "Start onboarding" does;
  assigning the owner `task.reassign`, as "Assign owner" does;
- a task that is already done is a 409 `task_not_open` (reload), not a 403.

### Gaps found against the engine (to settle with the backend team)

- **The runner's rule for who answers is wider than this page's.** It asks `case.release` for a
  release answer and `task.reassign` for an assign answer, as here. A task given to a person is
  theirs; one given to no one is for its role. It also lets these stand in: a holder of
  `task.reassign` who leads the task's department or sees every case of the tenant, the case owner
  for a task of a customer role, and a Workflow Test Console operator where the console is on.
  This page offers a task only to the role it is for.
- **A case reached through a task.** The Team Lead opens a case before its release when it
  has, or once had, a task for them (a failed lookup), and a function role one that has, or
  once had, a task for it (MDM's shell account), as the workflow runner's visibility has it
  (`_through_a_task` in `routes/cases.py`). The dashboard lists such a case while its task is
  open: on the Team Lead's Team Overview and on the queues of the department roles in `TASK_TAB` in
  `rules.py` (MDM, Credit, GPO; from
  `CaseSource.task_cases`), with "Respond to a task" as the next action. Once the task is
  answered the case leaves the dashboard and still opens by its address. The runner also shows a
  department specialist only the tasks assigned to them by the department's team lead; the
  Command Center has no such assignment yet, so the task shows to anyone in the role. The mock
  raises the shell-account task on every case early in onboarding, so MDM's queue lists all of
  those; the engine raises it only where a shell account is needed.
- **A case with no owner is read-only for a Specialist**, so the step 2 invitation tasks (48
  hours, failed call, 72 hours) cannot be answered until the Team Lead assigns an owner, though
  the engine raises them for the Specialist role at once.
- **Engine tasks have no assignee.** They go to the role, so they show "{role} queue" and cannot
  be handed off or reassigned; the engine has no reassign yet (the 21-step document's B21).
- **Open item Q6**: who gets the step 2 invitation tasks (Specialist or Team Lead) is not decided;
  the release says Specialist and the page follows it, showing the open question.
- An answer adds no entry to the activity history (the mock derives it from the case's state).

## Review & release (Sales)

On a case that waits for its release, the case's sales rep gets `releaseReview` in
`GET /api/cases/{id}` (`detail.release_review`): the opportunity's fields beside what the lookups
found, the differences to look at, and the onboarding configuration the system preset. Nobody
else gets it, and it is gone once the case is released. It holds customer data, so none of it is
logged (the logs carry the difference's id, how it was settled and the setting's key).

**Start Onboarding is the engine's release.** The button on the case page (on the Sales next
step and under the review) calls `POST /api/cases/{id}/release`, the same as the dashboard's, and
the mock records it as the review task's "Release" answer (`command_center.case.released`). The
task's other answers (run the lookups again, cancel the case) stay on the Tasks page.

**A difference never stops a release** (WF v2.1: Sales sees them highlighted and decides). The
prototype disables Start onboarding until every issue is resolved or overridden; here the button
stays on and the confirmation says how many are still open.

Not engine-backed (the prototype's behaviour, kept by the mock; same permission as the release,
`case.release`, and only the case's own rep):

| Action            | Route                                                                | What the mock does                                     |
| ----------------- | -------------------------------------------------------------------- | ------------------------------------------------------ |
| Resolve an issue  | `POST …/release-review/issues/{issue_id}` (`action: resolve`, `use`) | Takes the opportunity's or the lookup's value for both |
| Override an issue | the same route (`action: override`, a reason)                        | Keeps the opportunity's value                          |
| Change a setting  | `POST …/release-review/config/{key}` (a value, a reason)             | Changes the preset; one of the setting's options       |

The engine's own answer to wrong opportunity data is the mandatory-fields task ("Fields
corrected", which runs the lookups again). To settle with the backend team: whether resolving a
difference should raise `command_center.customer_data.corrected`, and where the onboarding
configuration lives (the engine has no such settings yet, so a change here changes nothing
downstream). Only `c12` has differences in the fixture (`release` in `mock_case_details.json`);
any other waiting case gets a plain review with nothing that differs.

## Limits of the mock

- **Starting onboarding sends no email.** Release ("Start onboarding") moves the case to the
  rep's Active tab and records the customer's invitation as sent, but the mock sends nothing:
  the real invitation is the workflow's (invitation-service) to send. A case with no owner that
  is waiting on Onboarding shows the Onboarding Team Lead as who it waits on
  (`_awaits_assignment` in `rules.py`).
- **One copy per process.** Assign and release change the mock held in memory, and
  which notifications a person has read is held in memory too. With several instances (or a
  serverless host that starts new ones) a change made on one is not seen on another, and all of
  it is lost on a restart. This goes away with a real source and a table for read state.
- **Personas.** With `ENVIRONMENT=local`, someone who holds a role but is not in the fixture
  acts as that role's persona. In a deployed environment that is off (403 `no_staff_record`)
  unless `CASE_MOCK_PERSONAS=true`.
- **Notification ids** are `role:case:kind`, so a condition that clears and comes back shows
  as already read. A real source should give each occurrence its own id.

## Deploy

The MPL-1064 and MPL-1078 behaviours (hold, resume, cancel, task answers, the case view detail,
assign and release answering with the owner) need `CASE_SOURCE=db` on the staff API and the
workflow runner in Temporal mode. With the mock source or a local-mode runner they cannot be
tested end to end.

Permissions: in a deployed database `onboarding.team_lead` holds `case.hold` and `case.cancel`
(migration `PERM_0002`) and, from the Release 1 sheet (migration `ROLE_0005`), `queue.view_own`,
`queue.view_team`, `task.reassign`, `case.view_cross_team` and `case.view_all_in_tenant`. The
runner's `app/permissions.py` needs one `VIEW` code (`queue.view_own`, `queue.view_team`,
`case.view_cross_team`) to read the case view and list the Team Lead's tasks, and one `ACT` code
(`document.review`, `signoff.business_unit`, `task.reassign`, `validation.override`) to answer a
task: `queue.view_*` give the first, `task.reassign` the second. The matrix is proposed, pending
product confirmation (an administrator can move the codes on the Permissions page).

## Plugging in real data

1. Write a class with the methods of `CaseSource` (`source.py`). It returns the plain records of
   `records.py` (`CaseRecord`, `StaffRecord`, `IncomingRecord`); map the real system's fields to
   them there, and nowhere else.
   - `identify(role, email)` returns the signed-in person's record in the case system, or raises
     `StaffNotFoundError` (the route answers 403 `no_staff_record`). The mock falls back to a
     persona per role; a real source should not.
   - `assign_owner` and `release` raise `CaseNotFoundError` or
     `CaseActionRefusedError(reason)` when the real system refuses. The role rules have already
     checked that the caller may act.
   - `last_synced_at()` says when the data was last refreshed; the dashboard shows a "data may be
     out of date" notice from it.
2. Add it to `SOURCES` in `__init__.py`, for example `"case_service": _case_service`. Leave it
   out of `LOCAL_ONLY`.
3. Set `CASE_SOURCE=case_service` in the environment. With `CASE_SOURCE` unset outside local and
   dev, the queue routes answer 503 rather than showing made-up customers.
4. Log every call to the real system with `duration_ms` and the outcome (ADR-0005).
5. Run `tests/test_queue.py` against the new source's test double: the role rules, the routes and
   the web app need no change. The API contract (`RoleQueueResponse` and friends) is in
   `packages/python/schemas` and `packages/js/api-types`, kept in step by the drift check.

Read notifications are the one other piece to replace: `get_notification_reads()` in
`__init__.py` hands the routes a `NotificationReadStore`; give it a database-backed class with the
same two methods (`read_ids`, `mark_read`).
