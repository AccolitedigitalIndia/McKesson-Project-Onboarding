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
| Assign owner, release, pick up                    | **Mock**: changes the in-memory copy, lost on restart              | `mock_source.py`                                  |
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

Each dashboard action needs its own code as well as `queue.view_own` (`ACTION_PERMISSION` in
`rules.py`; the routes declare the same codes): assigning an owner `task.reassign`, "Start
onboarding" `case.release`, picking up a handoff `case.pickup_handoff` (the last two are seeded by
migration `CCD_0002`). An action whose code the caller does not hold is not offered on the
dashboard, and calling its route is a 403. The role rules then decide which case it applies to.

Today the role that takes each action is fixed here (`ACTION_ROLE`): Sales / Account Manager
releases, the MDM Specialist picks up. In the workflow design these are tasks the engine raises
into a queue, and the queue names the roles that work it (`queue.roles`), so the role is
configuration, not code. When the engine-backed case source replaces the mock, `ACTION_ROLE` and
the holders of these two codes should be read from the task's queue. The launch confirmation
belongs to Sales / Account Manager (`sales.account_manager`): where the workflow design names
Sales Ops for that task, its queue maps to this role.

## Limits of the mock

- **One copy per process.** Assign, release and pick up change the mock held in memory, and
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
   - `assign_owner`, `release` and `pick_up_handoff` raise `CaseNotFoundError` or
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
