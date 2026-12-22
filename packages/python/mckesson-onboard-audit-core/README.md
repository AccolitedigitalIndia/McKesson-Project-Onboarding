# mckesson-onboard-audit-core

The audit store (MPL-1184). Add `@audited` to a route and every successful change it makes is
recorded in `audit.audit_log`: **what** changed (old and new value), **who** changed it (person and/or
calling service) and **when**. The table can only be added to: the database refuses UPDATE, DELETE
and TRUNCATE (migration `AUDIT_0001`; the table owner and a superuser can still undo that: ADR-0012 D2).

```python
from audit_core import audited


async def load_user(service: UserService, uid: UUID):  # gets the route's arguments by name
    user = await service.get(uid)
    if user is None:
        return None
    # a narrow projection: ids, status, flags. NOT the whole API model (it carries the email and the
    # Okta ids) and nothing that is personal data: the store can never be edited afterwards.
    return {"uid": user.uid, "status": user.status, "email": user.email}


@router.patch("/{uid}", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="user",
    action="update",
    load=load_user,
    session=get_session,  # the route's own session dependency
    redact_fields=("email",),  # the key shows in changed_fields, the value is [redacted]
)
async def update_user(uid: UUID, body: UserUpdate, service: Service, actor: Actor) -> object: ...
```

* `action`: `create`, `update`, `delete`, `status_change`, `override`, `approve`, `publish`.
* `load` is required, for a create too (it gets `result=`, what the handler returned): it is where
  the record is cut down to fields that are not personal data. It must be a **fresh read** (a session
  with `expire_on_commit=False` returns the object it already holds unless the query uses
  `populate_existing`).
* `session=` is the route's session dependency (what its repository uses). The audit row is written
  on that same session, so the request needs one database connection: a second one, taken while the
  first is held, would exhaust the pool under load (`itests/test_one_connection.py`). Without it the
  row is written through `app.state.session_factory` in a connection of its own.
* Resolvers `entity_uid`, `case_ref`, `tenant_uid`, `reason`, `rule_version`: a handler argument
  name, a field of the entity, or a function of `AuditContext`. `capture_before` defaults to "not for
  a create"; `ignore_fields` leaves bookkeeping columns (`updated_at`) out of the comparison.
* No row is written when the handler fails or nothing changed. An `override` without a reason or a
  person is refused with 422 before the handler runs.
* The row is written after the handler has committed. **Auditing never blocks or fails a request**:
  if the caller is unknown, a snapshot cannot be read, the row cannot be made or the store is down,
  the route answers as if it were not decorated and `audit_record_failed` is logged at ERROR (with
  the `stage`; error type only, never the values). The change IS made, so a retry is usually refused
  as a repeat (409) and does not write the missing row: the log line is the only trace.
* A handler may take `request: Request` itself (the workflow runner's `approve_task` does).
  FastAPI injects one `Request` per route, and the decorator needs the request too, so it leaves the
  handler's own `Request` parameters out of the route signature and passes the real request to them
  when it calls the handler. Without that, the decorator's parameter replaced the handler's and the
  call failed with `missing 1 required positional argument: 'request'` (a 500).
* A handler must be defined at module level (the decorator resolves its annotations with
  `typing.get_type_hints`, which cannot see names local to a function).
* The host app needs the authorization interceptor (`request.state.caller`); call
  `assert_audited_routes_declared(app)` at start-up.
* Read a history with `case_history(session, case_ref, scope=...)` (oldest first) or
  `entity_history`: the `TenantScope` is required (an empty one sees nothing; a row with no tenant is
  seen only by the super tenant). No HTTP export route exists yet.
* Credential-like keys (`password`, `token`, `secret`, `hash`, `answer`, `otp`, `apiKey`, `dob` ...)
  are never stored, at any depth, whatever their case or separators.

Tests: `pnpm test:audit` (no database), `pnpm test:audit:int` (needs `TEST_DATABASE_URL`).
