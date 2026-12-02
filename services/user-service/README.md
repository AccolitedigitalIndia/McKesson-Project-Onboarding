# user-service

Internal-only service: create, read, update and soft-delete users in the shared `onboard` schema,
using the shared `mckesson_db` models. A BFF calls it; never a browser. It runs no migrations: the
`db-migrate` image owns the schema. Default port 8003.

## Endpoints

| Method | Path                  | Behaviour                                                                                          |
| ------ | --------------------- | -------------------------------------------------------------------------------------------------- |
| POST   | `/users`              | create an internal or external user (201, `Location`)                                              |
| GET    | `/users`              | list; filters `tenant_uid`, `user_type`, `status`, `email`; `limit` (1..100, default 50), `offset` |
| GET    | `/users/{uid}`        | one user (external users include `addon_info`)                                                     |
| PATCH  | `/users/{uid}`        | change `display_name`, `email`, `status` only                                                      |
| PATCH  | `/users/{uid}/okta`   | record `okta_user_id`, `okta_status`, `okta_created_at` (external users; 404 otherwise)            |
| DELETE | `/users/{uid}`        | soft delete (`status = 'disabled'`), idempotent, 204                                               |
| POST   | `/users/{uid}/enable` | back to `active`                                                                                   |
| POST   | `/users/{uid}/tenants` | body `{"tenant_uid"}`: add a tenant (200, the user); 409 `already_member`                         |
| DELETE | `/users/{uid}/tenants/{tenant_uid}` | remove a tenant (204); 409 `last_tenant` for the user's only one              |
| GET    | `/users/{uid}/access` | staff access: active roles and permissions in a tenant (`tenant_uid`, default McKesson)            |
| POST/GET | `/auth-permissions`, `/auth-permissions/{uid}` | permissions: create (409 `code_conflict`), list (`q`, `is_active`), one              |
| PATCH/DELETE | `/auth-permissions/{uid}` | change `description` / `is_active` (the code is fixed); delete, 409 `in_use` while a role carries it |
| POST/GET | `/auth-groups`, `/auth-groups/{uid}` | roles: create (409 `name_conflict`), list (`q`, `is_active`), one                       |
| PATCH/DELETE | `/auth-groups/{uid}` | rename / describe / (de)activate; delete, 409 `in_use` while assigned to staff            |
| GET/PUT/POST | `/auth-groups/{uid}/permissions` | a role's permissions: list; PUT replaces the whole list; POST adds one (409 `already_mapped`) |
| DELETE | `/auth-groups/{uid}/permissions/{permission_uid}` | remove one permission from a role (204)                          |
| POST/GET | `/user-groups`, `/user-groups/{uid}` | give a staff member a role (tenant defaults to McKesson); list by `user_uid`, `group_uid`, `tenant_uid` |
| DELETE | `/user-groups/{uid}` | revoke the role (204)                                                                              |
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
- **Status:** `DELETE` and `/enable` are the intended way to change status (no write when already
  there). `PATCH` also accepts `status`, but prefer the two routes.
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

## Route guard (deny by default)

The shared `authz-core` interceptor runs before every route (`app/guard.py`; `session-core`'s `ServiceTokenResolver` says who is calling). Each route declares who may call it:

- `@public`: `/health` and `/ready` only.
- `@trusted_service`: every `/users`, `/auth-*` and `/user-groups` route. The caller is an internal service
  (`invitation-service`, or `bff-internal`'s `/admin/*`) holding the shared `X-Service-Token`; there is no user.
- `@requires("...")`: a call made for a signed-in user with the signed token a BFF mints per call; the permission
  is read from the database on that call. Only the demo routes below use it today.

A route that declares nothing is refused (403) and the service does not start (`assert_routes_declared`). `/docs`,
`/redoc` and `/openapi.json` sit outside the guard, so they are off unless `ENABLE_DOCS=true`.

## Guard demo (temporary)

Two routes show a user's permission being enforced end to end and are removed in a later PR, together with
the code that mounts them. They are off unless `ENABLE_GUARD_DEMO=true`, which also needs
`SERVICE_TOKEN_PUBLIC_KEYS` (a JSON object, key id -> PEM, from `scripts/gen_service_keys.py`).
They are guarded by the same app-wide guard as every other route.

| Method | Path                | Needs permission | Returns                                                       |
| ------ | ------------------- | ---------------- | ------------------------------------------------------------- |
| GET    | `/demo/whoami`      | `case.view`      | user, session and tenant ids and the caller's permission codes |
| GET    | `/demo/admin-only`  | `user.manage`    | the same                                                      |

The caller sends the service token that `bff-customer` mints (`Authorization: Bearer`, audience
`user-service`): 401 without a valid token or a live session, 403 without the permission.

## Run

```bash
# database up and migrated:  pnpm db:migrate
cd services/user-service
poetry install
DATABASE_URL=postgresql://user:pass@localhost:5432/db poetry run uvicorn --factory app.main:create_app --app-dir src --port 8003
```

`DATABASE_URL` and `USER_SERVICE_TOKEN` (at least 24 characters) are required (the service refuses to start without them); every route except `/health` and `/ready` needs the token in an `X-Service-Token` header, so only the BFF can call it (`bff-internal` reads the same `USER_SERVICE_TOKEN`, plus `USER_SERVICE_URL`); `sslmode=` and similar URL
options are handled by `mckesson_db.normalize_url`. `DB_POOL_SIZE` (default 5) sets the pool size.

Docker (build context is the repo root):
`docker build -f services/user-service/Dockerfile -t mckesson/user-service:local .`

## Tests

```bash
poetry run pytest                  # unit tests; integration tests are skipped
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/some_test_db poetry run pytest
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
