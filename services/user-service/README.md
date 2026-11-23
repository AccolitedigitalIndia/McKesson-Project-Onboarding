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
- **Errors** are `{"code", "message"}`. Rule violations come from the database constraints and are
  mapped to 409/422; unknown uids are 404; nothing from SQL or the driver, and no submitted values,
  reach the response.
- **Writes** are committed before the response is sent. `X-Actor-Uid` (optional) fills
  `created_by` / `updated_by`; it is attribution, not identity.
- **Logging:** no access log (email is a query parameter) and no personal data in logs.

## Run

```bash
# database up and migrated:  pnpm db:migrate
cd services/user-service
poetry install
DATABASE_URL=postgresql://user:pass@localhost:5432/db poetry run uvicorn --factory app.main:create_app --app-dir src --port 8003
```

`DATABASE_URL` is required (the service refuses to start without it); `sslmode=` and similar URL
options are handled by `mckesson_db.normalize_url`. `DB_POOL_SIZE` (default 5) sets the pool size.

Docker (build context is the repo root):
`docker build -f services/user-service/Dockerfile -t mckesson/user-service:local .`

## Tests

```bash
poetry run pytest                  # unit tests; integration tests are skipped
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/some_test_db poetry run pytest
```

Integration tests migrate the database to head and delete users between tests. The database name
must contain `test` and differ from `DATABASE_URL`. CI sets `REQUIRE_INTEGRATION=1`, so a missing
`TEST_DATABASE_URL` fails the build instead of skipping the tests.

This package has no `lint` or `typecheck` scripts: the pipeline runs `ruff` and `mypy` on it directly.

## Known gaps

- **No caller authentication.** The service must stay behind a ClusterIP and out of any public
  ingress: anyone who can reach the port can read and change users, including emails and names.
- **Email is not unique:** the schema has only a non-unique index on `lower(email)`.
- **Okta is not called:** new external users stay `sync_state = 'pending'`; `okta_login` follows an
  email change only while pending.
- **CI does not build the Docker image,** and there is no Kubernetes manifest yet.
