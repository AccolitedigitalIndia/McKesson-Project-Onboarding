# User service: CRUD API for users (design)

Branch: `feature/iam-user-crud-api` (from `feature/iam-user-auth-schema`).

## Intent

E5 needs one place that creates, reads, updates and removes users in the shared `onboard` schema, so
the BFFs and later tasks (Okta provisioning I2b, deprovisioning I29, invites I12) stop touching the
`user` table directly. This task delivers the CRUD API only.

## Goals

- A new internal-only FastAPI service, `services/user-service`, using the shared `mckesson_db`
  models and engine helper.
- Endpoints (all JSON, under `/users`):

| Method | Path | Behaviour |
| --- | --- | --- |
| POST | `/users` | create an internal or external user |
| GET | `/users` | list, paged (`limit` 1..100, default 50; `offset`), filter by `tenant_uid`, `user_type`, `status`, `email` (exact, case-insensitive) |
| GET | `/users/{uid}` | one user (external users include their Okta add-on info) |
| PATCH | `/users/{uid}` | change `display_name`, `email` or `status` only |
| DELETE | `/users/{uid}` | soft delete: `status = 'disabled'`, idempotent, 204 |
| POST | `/users/{uid}/enable` | `status = 'active'`, returns the user |
| GET | `/health` | liveness |

- The database stays the source of truth for its rules. The API does not copy them; it maps
  constraint violations (by constraint name) to clean errors: 409 for conflicts
  (`user_idp_uk`), 422 for rule violations (`user_tenant_fk`, `user_type`, `status`, `idp_pair`),
  404 for unknown uid. No SQL or driver text reaches the client.
- Creating an external user also creates its `user_addon_info` row (`okta_login` = email,
  `sync_state = 'pending'`) in the same transaction, for the later Okta tasks to pick up.
- Internal users default `tenant_uid` to `INTERNAL_TENANT_UID`; an internal user on any other
  tenant, or an external user on the internal tenant, is rejected by the database and returned as 422.
- Personal data (email, display name) is never logged.
- Own Dockerfile (non-root, same pattern as `example-service`), pipeline lint, type-check and test
  lines.

## Non-goals

- Authentication and authorization of callers (decided: the service is internal-only and never
  exposed outside the cluster; to be added later).
- Okta calls, invitations, sessions, groups and permissions endpoints, tenant CRUD.
- Hard delete (soft delete only, per the I28 design).
- Running migrations (the `db-migrate` Job owns them; this service never imports Alembic).
- A Kubernetes manifest and kind wiring (`example-service` has none either; follow-up).

## Anti-goals

- A second copy of the schema rules in Python that can drift from the database.
- Anything that lets a caller change `tenant_uid` or `user_type` after creation.

## Approaches considered

1. **New `services/user-service` (chosen by Navjeet).** Matches `services/README.md`, keeps the
   BFFs away from the shared database, one owner for user data.
2. Routes inside `bff-internal`. Less to build, but the BFF would own shared data and
   `bff-customer` would have to call it. Rejected.

Inside the service: thin routes, a repository layer holding all SQLAlchemy, async sessions from
`create_session_factory`, one transaction per request.

## Decisions

- Port 8003 (`bff-customer` 8000, `bff-internal` 8001, `example-service` 8002).
- Config from environment: `DATABASE_URL` (required), optional pool settings. App fails fast at
  startup if it is missing.
- `mckesson-db` is consumed as a Poetry path dependency; the Docker build context is the repo root
  (as for `bff-customer`).
- Audit columns: an optional `X-Actor-Uid` header fills `created_by` / `updated_by`. It is not
  authentication, only attribution; absent means null. (Gets replaced by real identity when auth lands.)
- Tests live in `services/user-service/tests/` (`unit/` with a fake repository, `integration/`
  against a real PostgreSQL via `TEST_DATABASE_URL`, skipped when unset, with the same
  "database name must contain test" guard as `db-migrations`). They never run in the migrations
  module's folder.

## Left to the builder

Exact Pydantic field names, error body shape (one `{code, message}` object is fine), pagination
envelope (`items`, `total`, `limit`, `offset`), logging setup, and CI line wording.

## Flagged for Sree (my calls)

- **No email uniqueness.** The schema has only a non-unique index on `lower(email)`, so the API does
  not enforce uniqueness; duplicates are possible until a constraint is added in a migration.
- **`X-Actor-Uid` is unauthenticated** until the auth task.
- **Okta status is left `pending`**: nothing here talks to Okta.
