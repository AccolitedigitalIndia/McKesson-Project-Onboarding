# Case service

Internal-only service (port 8006) that owns the onboarding **case**: the case row, its customer
sites, the start values and identifiers recorded on it, the workflow init/start and the record
check. Only the workflow runner calls it (`@trusted_service_for(WORKFLOW_RUNNER)`). It never
reads the runner's inbox and never writes `onboard.user*` (that is user-service).

Same layering as user-service: `routes/` -> `service.py` (logic and logging) -> `repository.py`
(all SQL), with `deps.py`, `guard.py`, `errors.py`, `config.py`, `db.py`, `callers.py`.
Every route is idempotent. Errors are `{"code", "message"}`.

Settings: `DATABASE_URL`, `CASE_SERVICE_TOKENS` (JSON `{"workflow-runner": "<24+ chars>"}`),
`ENVIRONMENT` (unset counts as production), `ENABLE_DOCS`, `DB_POOL_SIZE`.
It runs no migrations (the db-migrate image owns the schema).

Design: `docs/superpowers/specs/2026-12-16-case-service-design.md`.

```bash
pnpm --filter @mckesson/case-service test        # unit tests
TEST_DATABASE_URL=... pnpm --filter @mckesson/case-service test:int   # needs a throwaway DB
```
