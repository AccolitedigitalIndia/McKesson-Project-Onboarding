# Command Center case data

Author: Mehzabeen Malik

The My Queue dashboards read onboarding cases through one seam, `CaseSource` (`source.py`). Today
the only implementation is `MockCaseSource` (`mock_source.py`, the fixture `mock_cases.json`, held
in memory). When the case/workflow service or the Salesforce sync is ready, it implements the same
Protocol and nothing else changes.

## What is real and what is mock

| Piece                                             | Today                                                              | Where                                             |
| ------------------------------------------------- | ------------------------------------------------------------------ | ------------------------------------------------- |
| Who is signed in, and their roles and permissions | Real: session, `onboard.user`, `user_group`, the permission matrix | `app/authz_wiring.py`, `app/deps.py`              |
| Which dashboard a role lands on                   | Real: decided from `GET /api/access`                               | `apps/web-internal/src/features/queue/landing.ts` |
| Which cases a role sees, next action, actions     | Real rules, over whatever the source returns                       | `rules.py`                                        |
| The cases, staff workloads, incoming practices    | **Mock**                                                           | `mock_source.py`, `mock_cases.json`               |
| Assign owner, release                             | **Mock**: changes the in-memory copy, lost on restart              | `mock_source.py`                                  |
| Which notifications a person has read             | **In memory**, per signed-in user, lost on restart                 | `NotificationReadStore` in `notifications.py`     |
| The sign-in itself, with the local mock sign-in   | **Mock** staff held in memory (`SIGNIN_GATEWAY=mock`, local only)  | `app/mock/users.py`, `app/mock/federation.py`     |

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
can only be assigned to a specialist in the tenant that owns it.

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

What the workflow design (WF v2.1, `WF_V2_Flow 10.html`) settles, and these rules follow:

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
  case's tenant (the user-service's staff check, the rule the assign task applies too)
  (`services/mckesson-onboard-workflow-runner/src/app/runtime/owner_release.py`). An unowned case
  is the Team Lead's, as above. The mock's `reassigned` flag and its notification are still mock:
  nothing in the runner records "reassigned because the owner left" yet.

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
