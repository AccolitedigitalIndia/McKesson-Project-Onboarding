# ADR-0012: The audit store and the `@audited` route decorator

- **Status:** Proposed (MPL-1184). Partly delivered: see section 5 for each acceptance criterion.
- **Date:** 2026-12-21
- **Scope:** recording who changed what and when, for a route that changes a value or a status.
  **Out of scope (follow-ups):** the audit export route and its permission (AC6), recording
  milestone and timer events and the creation of a Project or Onboarding Account (AC2), a route that
  uses `action="override"` (AC4, AC5), archiving a re-sent rejected document (AC7), the daily
  retention job (AC8), and every route not listed in section 4.

## 1. Context

- Compliance needs the history of each case to be trustworthy (MPL-1184). Until now the only
  record of a change was a log line (ids only, not a record) and `config.config_change_log`
  (the configurator's own, in the `config` schema, which blocks UPDATE but not DELETE).
- A logged line is not an audit record: logs are masked, expire, and cannot be queried by case.

## 2. Decision

1. **D1: one table, `audit.audit_log`** (migration `AUDIT_0001`), in its own schema so it is not one
   of the `onboard` tables the models and `alembic check` describe. One row per recorded change:
   `occurred_at`, `action`, `entity_type`, `entity_uid`, `case_ref`, `tenant_uid`, who (`actor_uid`
   for a person, `actor_service` for the calling service, `idp_user_id`, `session_uid`), what
   (`old_values`, `new_values`, `changed_fields`), `rule_version`, `reason`, `request_id`, `route`.
2. **D2: append-only in the database.** Triggers refuse UPDATE, DELETE and TRUNCATE for every writer
   (the API and plain SQL alike). A row with no time, no action, or neither a person nor a service is
   refused, and an `override` needs a reason and a person. **The triggers do not stop the table
   owner or a superuser** (`DISABLE TRIGGER`, `DROP TABLE`): the application must connect as a role
   that does not own the table. No per-service database roles exist in this repository yet, so that
   is a deployment step; until it is done AC1 holds against SQL run by the application, not against
   its owner. Rows leave the table only through a retention job that disables the triggers on
   purpose (not built). Downgrading `AUDIT_0001` drops the table and every row: never in an
   environment whose history matters.
3. **D3: audit by decorating the route.** `audit_core.audited(entity=, action=, load=, ...)`. The
   decorator runs `load` (given the route's own arguments by name) before and after the handler,
   compares the snapshots and writes one row. It writes nothing when the handler fails or nothing
   changed (`ignore_fields` leaves out `updated_at` and the like). A create has no old value; the
   record shows who created it. `load` is required (a create too): it is where the record is cut
   down, so a whole API model is never stored by default. A loader must return a fresh read and only fields that are not
   personal data.
4. **D4: who.** From the authorization interceptor (`request.state.caller`): the signed-in person; for
   a trusted service the service name, plus the person it names in `X-Actor-Uid`. Never a name, an
   email or a token. **The person is what the calling service asserts**: any service admitted to the
   route can name any user, so the record shows who the service said, not who was verified. A
   malformed `X-Actor-Uid` leaves the person empty (the service is still recorded).
   `assert_audited_routes_declared(app)` refuses to start with an audited route that has no
   authorization declaration.
5. **D5: no personal data.** The store can never be edited, so a value that should not be there
   cannot be taken out. Credential-like keys are never stored, at any depth, whatever their case or
   separators (`password`, `token`, `otp`, `apiKey` ...); a route lists its own with
   `redact_fields` (they show in `changed_fields`, the value is `[redacted]`). A loader returns a
   narrow projection, never a whole API model: the user routes store ids, status, flags and the
   tenant list (not the email, the name or the Okta login), the task routes the case, the role and
   the state.
6. **D6: tenants.** `tenant_uid` is set when the route knows one tenant (a task, a role assignment);
   a user belongs to several, and a user's snapshot lists all of them, so user rows have none (a
   row tagged with one tenant would show that tenant the ids of the others). `case_history` and `entity_history` take a
   required `TenantScope` (ADR-0008): an empty scope sees nothing, and a row with no tenant is
   seen only by the super tenant. The export route must build the scope with
   `mckesson_db.access.tenant_scope` and be tested for cross-tenant reads.
7. **D7: the audit never blocks a request, and its failure is not silent.** `@audited` only marks a
   route as recorded. The row is written in its own transaction after the handler has committed (the
   repositories commit for themselves). If the caller is unknown, a snapshot cannot be read, the row
   cannot be made or the store is down, the route still runs and answers exactly as if it were not
   decorated, and `audit_record_failed` is logged at ERROR (with the stage; the error type only).
   **A retry does not write the missing row** (the change is already there, so nothing differs), so
   that log line is the only trace: alert on it. (An earlier version answered 503 `audit_unavailable`;
   it was dropped because an audit fault must not stop staff from working.) The one refusal left is
   an `override` without a reason or a person (422, before the handler runs): the reason is part of
   what an override is. A handler may take `request: Request` itself: FastAPI injects one `Request`
   per route, so the decorator leaves the handler's own out of the route signature and passes the real
   request to it when it calls the handler (before this, the decorator's parameter replaced the
   handler's and the call failed with a missing argument: a 500 on task approve).

## 3. Consequences

- **A crash between the handler's commit and the audit write loses the record**, and so does a failed
  write. Writing the row in the handler's own transaction, before its commit, would close the gap;
  it needs each repository to leave the commit to the decorator and is not built. (The row is
  already written on the route's own session, but after the handler's commit.)
- The before and the after are read outside the handler's transaction: two requests that change the
  same entity at the same moment can each be recorded with the other's field changes (and two
  concurrent identical status changes can both be recorded).
- One extra read before the handler and one after, per audited call. The audit row is written on the
  route's own session (`session=`), so a request needs one connection, not two.
- `idp_user_id` (the identity provider's user id, not an email) is stored on every row: it is an id,
  like the user ids in the record.
- `config.config_change_log` stays as it is; the configurator routes are not decorated here.

## 4. Adopted so far

`user-service`: user create, update, Okta details, invite, disable, enable, add and remove tenant;
role assignment and revoke; a role's permissions (set, add, remove); a permission and a role
themselves (create, update, deactivate: entities `permission` and `role`). These last routes **need a
`reason`** in the body (1 to 500 characters, 422 without one; a DELETE carries it as its body), kept
in the `reason` column: who changed a permission or a role, when, and why. The loaders keep the id,
the code or name, the description, the type and whether it is on, never more.
`workflow-runner`: task approve and assign (the case is the `case_ref`).
A role assignment that is switched back on (it had been revoked) is recorded as a `create` with no
old value. User rows have no `tenant_uid` (D6).
Not yet: a role's permissions set by a migration (SQL, not a route, so no row), tenant create, the Okta status
event and invitation-bounce routes, and the runner's outbox retry, document upload, event and timer
routes. A route that changes data without `@audited` leaves no audit record.

## 5. Acceptance criteria of MPL-1184

| AC  | State |
| --- | ----- |
| AC1 | Done against SQL run by the application (D2); not against the table owner. |
| AC2 | Not done (milestone and timer events, creation of a Project or Onboarding Account). |
| AC3 | Partly: old and new value, who and when are recorded; `rule_version` is a column no route fills yet. |
| AC4, AC5 | Done in the decorator and the table (422 `reason_required`, `audit_log_override_ck`); no route uses `override` yet. |
| AC6 | Partly: `case_history` returns a case in time order, tenant-scoped; no HTTP route or permission yet. |
| AC7, AC8 | Not done. |
