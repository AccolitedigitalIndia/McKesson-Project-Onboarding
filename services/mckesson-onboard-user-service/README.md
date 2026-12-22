# user-service

Internal-only service: create, read, update and soft-delete users in the shared `onboard` schema,
using the shared `mckesson_db` models. A BFF calls it; never a browser. It runs no migrations: the
`db-migrate` image owns the schema. Default port 8003.

## Endpoints

| Method | Path                  | Behaviour                                                                                          |
| ------ | --------------------- | -------------------------------------------------------------------------------------------------- |
| POST   | `/users`              | create an internal or external user (201, `Location`)                                              |
| GET    | `/users`              | list; filters `tenant_uid`, `user_type`, `status`, `email`; `limit` (1..100, default 50), `offset` |
| GET    | `/users/inactive`     | active users with no sign-in for `days` (no upper limit; default from `INACTIVE_USER_DAYS`); `user_type`, `limit`, `offset`; read-only; `bff-internal` only |
| GET    | `/users/{uid}`        | one user (external users include `addon_info`)                                                     |
| PATCH  | `/users/{uid}`        | change `display_name`, `email`, `status` only                                                      |
| PATCH  | `/users/{uid}/okta`   | record `okta_user_id`, `okta_status`, `okta_created_at` (external users; 404 otherwise)            |
| POST   | `/users/okta-status-events` | an Okta lifecycle event for the user with that Okta id (`bff-customer` only); see below |
| POST   | `/users/okta-status-events/{okta_event_id}/factors-reset` | record that the factor reset of that event was done (`bff-customer` only) |
| DELETE | `/users/{uid}`        | soft delete (`status = 'disabled'`), idempotent, 204                                               |
| POST   | `/users/{uid}/enable` | back to `active`                                                                                   |
| POST   | `/users/{uid}/tenants` | body `{"tenant_uid"}` or `{"tenant_code"}` (with `create_tenant` and `tenant_name`, a code no tenant has yet creates the customer tenant): add a tenant (200, the user); 409 `already_member` |
| POST   | `/tenants`            | create a customer tenant (201; repeat-safe; 409 `tenant_code_taken`); `workflow-runner` only        |
| GET    | `/tenants`, `/tenants/{uid}` | customer tenants by `uids` (up to 200) / one; `workflow-runner` only (internal tenants are 404) |
| GET    | `/tenants/by-name?name=` | the customer tenants with this name (case and edge spaces ignored, at most 5; internal tenants never); `workflow-runner` only. The runner uses it so a customer name is not used twice |
| GET    | `/role-members`       | active users holding a role (`role`, `tenant_uids`; needed for an external role, the match is on the tenant of the assignment); `workflow-runner` only |
| GET    | `/users/{uid}/staff-check` | `tenant_uid`: is the user active internal staff with a role in that tenant; `workflow-runner` only |
| DELETE | `/users/{uid}/tenants/{tenant_uid}` | remove a tenant (204); 409 `last_tenant` for the user's only one              |
| POST   | `/tenant`             | the customer tenant of a Salesforce Account (`workflow-runner` only): body `{"tenant_code", "name", "salesforce_account_id"}`; 201 made, 200 found (a returning customer, or the same event again); 409 `tenant_code_taken`. Safe to repeat |
| PUT    | `/tenants/{tenant_uid}/primary-contact` | the customer's contact as a user of the tenant and its primary (`workflow-runner` only); 409 `user_disabled`, 422 `current_user_not_in_tenant`. Safe to repeat |
| GET    | `/tenants/{tenant_uid}/staff/{user_uid}` | whether the user is an active staff member of the tenant and the roles they hold, for the runner's check before a case is given to them (`workflow-runner` only); 404 `user_not_found` |
| GET    | `/tenants/{tenant_uid}/primary-users` | the primary users of the tenant and its member count (`workflow-runner` only)               |
| GET    | `/users/{uid}/access` | staff access: active roles and permissions in a tenant (`tenant_uid`, default McKesson)            |
| POST/GET | `/auth-permissions`, `/auth-permissions/{uid}` | permissions: create (409 `code_conflict`), list (`q`, `is_active`), one. Every call that changes a permission or a role (this row to the `/auth-groups/{uid}/permissions` rows) needs a `reason` in its body, 1 to 500 characters (422 without one; a DELETE takes `{"reason": "..."}` as its body); it is audited with the reason (ADR-0012) |
| PATCH/DELETE | `/auth-permissions/{uid}` | change `description` / `is_active` (the code is fixed); delete deactivates it (204; the row stays, `deactivated_at` says since when; a second delete is 404, `GET` still returns it) |
| POST/GET | `/auth-groups`, `/auth-groups/{uid}` | roles: create (`role_type` `internal` or `external` is required, 422 without it; 409 `name_conflict`), list (`q`, `is_active`), one |
| PATCH/DELETE | `/auth-groups/{uid}` | rename / describe / (de)activate (`role_type` cannot be changed, 422); delete deactivates it (204; its mappings and assignments stay but grant nothing) |
| GET/PUT/POST | `/auth-groups/{uid}/permissions` | a role's permissions: list; PUT replaces the whole list; POST adds one (409 `already_mapped`) |
| DELETE | `/auth-groups/{uid}/permissions/{permission_uid}` | deactivate one permission of a role (204; adding it again switches it back on) |
| POST/GET | `/user-groups`, `/user-groups/{uid}` | give a staff member a role (tenant defaults to McKesson; 422 `role_not_for_staff` for an `external` role); list by `user_uid`, `group_uid`, `tenant_uid` |
| DELETE | `/user-groups/{uid}` | revoke the role: deactivates the assignment (204; assigning again switches it back on) |
| GET    | `/health`             | liveness                                                                                           |
| GET    | `/ready`              | readiness: 200 when the database answers, 503 otherwise                                            |

- **Tenants:** a user belongs to one or more tenants (`onboard.user_tenant`). Responses carry
  `tenant_uids` (oldest membership first), not `tenant_uid`. A tenant of the other type than the
  user (internal vs external) is 422 `tenant_mismatch`. The service keeps every user at >= 1 tenant;
  the database does not require it.
- **Create:** the user's first tenant is `tenant_uid`. Internal users default it to the McKesson
  tenant; external users need a tenant, by `tenant_uid` **or** `tenant_code` (exactly one; an
  unknown code is 422 `tenant_not_found`). `is_primary` (default `false`, external only) is stored
  on `user_addon_info`.
  An external user also gets a `user_addon_info` row with `sync_state = 'pending'`. `status` is
  optional: `invited` (external users only; the invitation-service sets it when it sends the Okta
  email) or `active` (the default); `disabled` is not a starting state.
  `retention_days` is not accepted. A second external user with the same email (any case) is 409
  `email_conflict`.
- **Okta details:** `PATCH /users/{uid}/okta` changes only the fields sent and stamps
  `last_synced_at`; `sync_state` is untouched (it turns `synced` on the first sign-in). An Okta id
  already linked to another user is 409 `okta_id_conflict`.
- **Okta lifecycle events (MPL344-D1), Okta is the source of truth for status:** an event is applied whatever the user's status was and whoever caused it. So an unsuspend, activate or password change can re-enable a user an OnBoard administrator disabled, and a password set during an invitation can make the invitee `active` before sign-up completes. Recording who disabled a user (so Okta cannot undo a staff decision) is a follow-up, not built. `POST /users/okta-status-events` with `okta_user_id`,
  `okta_event_id`, `event_type` and `occurred_at` (Okta's `published` time). unsuspend makes the
  user `active`, suspend and deactivate `disabled` (deactivate also clears `okta_activated_at`:
  bff-customer resets the person's Okta factors when they are reactivated, so that activation is a
  new set-up and records a new time), and `user.lifecycle.delete.initiated` puts the
  user back to `invited` with the Okta id (and its dates) cleared, so a new invitation creates a
  new Okta user. `user.lifecycle.activate` and `user.account.update_password` do not tell the
  outcome (activate ends in PROVISIONED or ACTIVE; a password change can be what makes a
  reactivated user ACTIVE), so they also carry `okta_status`, Okta's status read by the caller
  (required for these two, 422 for the others), and the user follows it: `STAGED` / `PROVISIONED`
  -> `invited` (pending user action), `ACTIVE` -> `active`, `SUSPENDED` / `DEPROVISIONED` ->
  `disabled`; any other status is recorded and the user status kept. A new invitee also becomes
  `active` when bff-customer completes their sign-up. `okta_status` follows. Every event is kept in
  `onboard.user_okta_status_event`; a redelivered event id writes nothing (`duplicate: true`), and an
  event older than one already applied, or about an Okta account the user no longer has, is kept as
  `superseded` without changing the user. `occurred_at` is required (422 without it). The answer is `{outcome, duplicate, status_before, factors_reset_at, user}`; `POST /users/okta-status-events/{okta_event_id}/factors-reset` (`bff-customer` only, 204) records that the factor reset of a reactivation was done, so a late redelivery does not reset again;
  404 `not_found` when no external user has (or had) the Okta id. Lock-out and password expiry are
  not accepted (422) until Open Question Q5 is answered.
- **Status:** `DELETE` and `/enable` are the intended way to change status (no write when already
  there). `PATCH` also accepts `status`, but prefer the two routes.
- **Inactivity report:** `GET /users/inactive` counts from `last_login_at`, or from `created_at` for a user
  who never signed in. Only `active` users are listed (disabled are already deactivated, invited have
  not started). Longest-inactive first; each row has `inactive_since` and `days_inactive`. It changes
  nothing: the staff app decides what to do with the list. `days` has no upper limit and no built-in
  default: send `?days=N`, or set `INACTIVE_USER_DAYS` (a whole number of at least 1) to give calls
  without `days` a window. With neither the answer is 422 `days_required`. Only `bff-internal` may call it.
- **Email lookup:** `GET /users?email=` is exact and case-insensitive. Email is not unique, so it
  can return several rows; callers must handle a list.
- **Roles are the portal's own** (staff only): created and assigned from the admin screen, never
  read from Okta. `user_group` is (user, role, tenant); only internal users hold roles (422
  `not_staff`), the user must belong to the tenant (422 `not_a_member`), a repeat is 409
  `already_assigned`. Inactive roles and permissions count for nothing in `/users/{uid}/access`.
  The service has no user sign-in: `bff-internal` (`/admin/*`) checks `roles.manage` in front of
  it, and the shared `X-Service-Token` is what makes `X-Actor-Uid` believable.
- **Errors** are `{"code", "message"}`. Rule violations come from the database constraints and are
  mapped to 409/422; unknown uids are 404; nothing from SQL or the driver, and no submitted values,
  reach the response.
- **Writes** are committed before the response is sent. `X-Actor-Uid` (optional) fills
  `created_by` / `updated_by`; it is attribution, not identity.
- **Logging:** no access log (email is a query parameter) and no personal data in logs.

## Deactivating roles, permissions, mappings and assignments

`DELETE` on a role, a permission, a role-permission mapping or a role assignment never removes the row: it sets
`is_active = false` and the database fills `deactivated_at` (a trigger keeps the two in step). Access is read
from active rows only, so a deactivated item grants nothing on the next call.

- **A deactivated name stays reserved.** `group_name` and permission `code` are unique across active and
  inactive rows, so creating a role or permission with the name of a deactivated one is a 409
  (`name_conflict` / `code_conflict`). To use the name again, reactivate the old one with
  `PATCH {"is_active": true}`. A second `DELETE` on an inactive role or permission is a 404, but a `GET` of it by id still returns it (200,
  with `is_active: false`).
- **Reactivating a role restores everything it had.** Its mappings and its staff assignments were kept, so
  turning the role back on gives every permission and every assigned staff member their access again at once.
- **Adding a pair again revives it.** Mapping a permission to a role, or assigning a role to a user, that was
  deactivated switches the same row back on (no second row). Two admins doing it at once: one gets 409.
- **Where to find an inactive one.** The role and permission lists take `is_active`: `GET /auth-groups?is_active=false`
  (and the same for `/auth-permissions`) lists the deactivated ones, which is how an admin finds a role to
  reactivate. A role's mappings and the staff assignments list active rows only, and there is no way yet to read
  the inactive ones (an `include_inactive` filter is a possible follow-up).
- **The dev/QA CSV import re-grants** a role an admin revoked by hand, because it reactivates the assignment.
- **Downgrading `SOFTDEL_0001` deletes** every inactive mapping and assignment: do not run it on QA or
  production after real revocations.

## Route guard (deny by default)

The shared `authz-core` interceptor runs before every route (`app/guard.py`; `session-core`'s `ServiceTokenResolver` says who is calling). Each route declares who may call it:

- `@public`: `/health` and `/ready` only.
- `@trusted_service`: every `/users`, `/auth-*` and `/user-groups` route. The caller is an internal service
  (`invitation-service`, or `bff-internal`'s `/admin/*`) holding the shared `X-Service-Token`; there is no user.
- `@requires("...")`: a call made for a signed-in user with the signed token a BFF mints per call; the permission
  is read from the database on that call. No route uses it yet.

### Callers and what each can do

Each caller's key admits only the routes below (`@trusted_service_for`); any other route is a 403 `service_not_allowed`. The routes that change an external user's status or Okta details are the sensitive ones.

| Caller               | Routes it may call                                                                                                             |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| `bff-customer`       | `POST /users/okta-status-events` (and its `/factors-reset`), `POST /users/invitation-bounces`                                                              |
| `invitation-service` | `POST /users`, `GET /users`, `PATCH /users/{uid}/okta`, `DELETE /users/{uid}/invitation-bounce`                                 |
| `workflow-runner`    | `POST /tenants` (a customer tenant, repeat-safe), `GET /tenants/{uid}` and `GET /tenants?uids=` (up to 200), `POST /users` (the contact, also `pending_approval`), `GET /users` (external users only), `POST /users/{uid}/tenants`, `GET /role-members?role=&tenant_uids=` (the active users who hold a role), `GET /users/{uid}/staff-check?tenant_uid=` (active internal staff with a role in the tenant), `GET /users/{uid}/access` (a person's permissions, also `bff-internal`); and, for a case, `POST /tenant`, `PUT /tenants/{uid}/primary-contact`, `GET /tenants/{uid}/primary-users`, `GET /tenants/{uid}/staff/{user_uid}` |
| `bff-internal`       | the rest of `/users` (`GET /users/{uid}`, `GET /users/inactive`, `PATCH`, `DELETE`, `/enable`, tenants), `/auth-*`, `/user-groups` |

**The runner is kept to customers by the service itself (ADR-0008).** Whatever the runner sends: `POST /users` makes an `external` user only, always `pending_approval` (the default when it sends no status; `active` or `invited` are refused: an account is activated by the invitation steps, never by the runner; `is_primary` is not limited, a pending primary holds no session and no permission), in an existing external tenant (422 `runner_external_only`, `runner_status_refused`); `POST /users/{uid}/tenants` takes an external user into an external tenant only. Anything else the runner asks of these two routes is ONE answer, 404 `not_found` (an unknown user, a staff user, an unknown tenant, the super tenant or any internal tenant, also by tenant code), so a leaked runner key cannot tell staff uids or internal tenants from missing ones (`POST /tenants` still answers 409 `tenant_code_taken` for a code an internal tenant owns: the runner relies on it, the message is generic); `GET /users` needs `tenant_uid` or an exact `email` and refuses `q` (422 `runner_scope_required`, `runner_search_refused`); `GET /role-members` for a customer (external) role needs `tenant_uids` (422 `tenant_uids_required`), while a staff (internal) role may be listed without it (staff are not tenant data). `GET /users/{uid}/access` (runner, configurator-service, bff-internal) is an unrestricted read for those trusted callers: it returns the roles and permissions of the one uid asked about, empty for a user who is not an ACTIVE staff member (disabled, pending, a customer contact), so a disabled person keeps no permission another service checks here; any database error is a 503 `store_unavailable`, never a 200: callers must treat anything but a 200 with a permission as a refusal. Pinned in `tests/test_runner_limits.py` and `itests/test_runner_reads.py`. The other callers are unchanged.


**`bff-customer` can change any external user's status.** Before MPL344-D1 its key could only record an email bounce. `POST /users/okta-status-events` now lets it set any external user to `invited`, `active` or `disabled` (and clear their Okta id) for the Okta id it sends. The service does not check that the event came from Okta: it trusts the caller, and `bff-customer` accepts the call only from Okta's event hook, behind the hook secret. So the `bff-customer` key (`USER_SERVICE_TOKENS["bff-customer"]`) must be handled as a key that can disable or re-invite customers, and the hook secret (`OKTA_EVENT_HOOK_SECRET`) protects the same power from the other side. Every applied, duplicate and superseded event is kept in `onboard.user_okta_status_event`, so a change can be traced to the Okta event id.

A route that declares nothing is refused (403) and the service does not start (`assert_routes_declared`). `/docs`,
`/redoc` and `/openapi.json` sit outside the guard, so they are off unless `ENABLE_DOCS=true`.

## Run

```bash
# database up and migrated:  pnpm db:migrate
cd services/mckesson-onboard-user-service
poetry install
DATABASE_URL=postgresql://user:pass@localhost:5432/db poetry run uvicorn --factory app.main:create_app --app-dir src --port 8003
```

`DATABASE_URL` and `USER_SERVICE_TOKENS` are required (the service refuses to start without them). `USER_SERVICE_TOKENS` is a JSON object with one key per calling service, each at least 24 characters and different from the others, for example `{"bff-internal": "...", "invitation-service": "...", "bff-customer": "..."}` (names: `bff-internal`, `invitation-service`, `bff-customer`, `workflow-runner`; any other name stops the start). Every route except `/health` and `/ready` needs a key in an `X-Service-Token` header, and the key says which service is calling: each route admits only the services it names (`@trusted_service_for`, see `app/callers.py`), so a key taken from one service opens only that service's routes (any other route is a 403 `service_not_allowed`). Each caller sends its own key as its `USER_SERVICE_TOKEN` (`bff-internal`, `invitation-service`, `bff-customer`), plus `USER_SERVICE_URL`; the old single shared `USER_SERVICE_TOKEN` is not read here any more; `sslmode=` and similar URL
options are handled by `mckesson_db.normalize_url`. `DB_POOL_SIZE` (default 5) sets the pool size. `INACTIVE_USER_DAYS` (optional, whole number >= 1) is the window `GET /users/inactive` uses when the caller sends no `days`; unset means callers must send it.

Docker (build context is the repo root):
`docker build -f services/mckesson-onboard-user-service/Dockerfile -t mckesson/user-service:local .`

## Tests

```bash
poetry run pytest tests            # unit tests: no database
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/some_test_db poetry run pytest itests
```

Integration tests migrate the database to head and delete users between tests. The database name
must contain `test` and differ from `DATABASE_URL`. A CI job that provides a database should set
`REQUIRE_INTEGRATION=1`, so a missing `TEST_DATABASE_URL` fails the build instead of skipping the
tests (no such job exists yet).

This package has no `lint` or `typecheck` scripts: the pipeline runs `ruff` and `mypy` on it directly.

## Known gaps

- **No caller authentication.** The service must stay behind a ClusterIP and out of any public
  ingress: anyone who can reach the port can read and change users, including emails and names.
- **Email is not unique:** the schema has only a non-unique index on `lower(email)`.
- **Okta is not called:** new external users stay `sync_state = 'pending'`; `okta_login` follows an
  email change only while pending.
- **CI does not build the Docker image,** and there is no Kubernetes manifest yet.
