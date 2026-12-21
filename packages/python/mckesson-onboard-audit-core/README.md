# mckesson-onboard-audit-core

The audit store (MPL-1184). Add `@audited` to a route and every successful change it makes is
recorded in `audit.audit_log`: **what** changed (old and new value), **who** changed it (person and/or
calling service) and **when**. The table can only be added to: the database refuses UPDATE, DELETE
and TRUNCATE (migration `AUDIT_0001`).

```python
from audit_core import audited


async def load_user(service: UserService, uid: UUID):  # gets the route's arguments by name
    user = await service.get(uid)
    return None if user is None else UserOut.model_validate(user)


@router.patch("/{uid}", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL)
@audited(entity="user", action="update", load=load_user, redact_fields=("email", "display_name"))
async def update_user(uid: UUID, body: UserUpdate, service: Service, actor: Actor) -> object: ...
```

* `action`: `create`, `update`, `delete`, `status_change`, `override`, `approve`, `publish`.
* A create needs no `load`: the new value is what the handler returned (or load it with `result=`).
* Resolvers `entity_uid`, `case_ref`, `tenant_uid`, `reason`, `rule_version`: a handler argument
  name, a field of the entity, or a function of `AuditContext`.
* No row is written when the handler fails or nothing changed. An `override` without a reason or a
  person is refused with 422 before the handler runs.
* The row is written after the handler has committed, in its own transaction. If it cannot be
  made or stored the client gets 503 `audit_unavailable` (the message says the change WAS made) and an `audit_record_failed` ERROR is logged; a retry does not write the missing row.
* The host app needs `app.state.session_factory` and the authorization interceptor
  (`request.state.caller`); call `assert_audited_routes_declared(app)` at start-up.
* Read a history with `case_history(session, case_ref, scope=...)` (oldest first) or `entity_history`: the `TenantScope` is required (an empty one sees nothing). No HTTP export route exists yet.
* Credential-like keys (`password`, `token`, `secret`, `hash`, `answer`, `otp`, `apiKey` ...) are never stored, at any depth. The store cannot be edited, so a loader returns only fields that are not personal data (not a whole API model), and a fresh read (use `populate_existing`).

Tests: `pnpm test:audit` (no database), `pnpm test:audit:int` (needs `TEST_DATABASE_URL`).
