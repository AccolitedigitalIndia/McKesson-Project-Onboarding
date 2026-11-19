# user-service

Internal-only service: create, read, update and soft-delete users in the shared `onboard` schema,
using the shared `mckesson_db` models. Never exposed to a browser (a BFF calls it). It runs no
migrations: the `db-migrate` image owns the schema.

## Endpoints

| Method | Path | |
| --- | --- | --- |
| POST | `/users` | create an internal or external user (201, `Location`) |
| GET | `/users` | list; filters `tenant_uid`, `user_type`, `status`, `email`; `limit` (1..100, default 50), `offset` |
| GET | `/users/{uid}` | one user (external users include `addon_info`) |
| PATCH | `/users/{uid}` | change `display_name`, `email`, `status` only |
| DELETE | `/users/{uid}` | soft delete (`status = 'disabled'`), idempotent, 204 |
| POST | `/users/{uid}/enable` | back to `active` |
| GET | `/health` | liveness |

Errors are `{"code", "message"}`. Rule violations come from the database constraints and are
mapped to 409/422; unknown uids are 404. `X-Actor-Uid` (optional) fills `created_by` / `updated_by`.

## Run

```bash
# database up and migrated:  pnpm db:migrate
cd services/user-service
poetry install
DATABASE_URL=postgresql://user:pass@localhost:5432/db poetry run uvicorn --factory app.main:create_app --app-dir src --port 8003
```

Docker (build context is the repo root): `docker build -f services/user-service/Dockerfile -t mckesson/user-service:local .`

## Tests

```bash
poetry run pytest                     # unit only: integration tests are skipped
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/some_test_db poetry run pytest
```

Integration tests migrate the database to head and delete users between tests. The database name
must contain `test` and differ from `DATABASE_URL`.

## Known gaps

- No caller authentication (internal-only; to be added). `X-Actor-Uid` is attribution, not identity.
- Email is not unique: the schema has only a non-unique index, so the API does not enforce it.
- Okta is not called: new external users get `user_addon_info.sync_state = 'pending'`.
