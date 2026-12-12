# authz-core

Route authorization for the McKesson backends, the same in every service: deny by default.

- Each route declares what it needs: `@public`, `@authenticated`, `@requires(...)`,
  `@requires_any(...)` or `@trusted_service` (`authz_core.declarations`).
- One `Interceptor(resolver, permissions)` per app, registered before any route:
  `FastAPI(dependencies=[Depends(interceptor)])`. Permissions are read from the database on every
  call (`DbPermissionSource`); a store failure or timeout is 503, never an allow.
- `assert_routes_declared(app)` at start-up refuses an app that would leave a route open.

The package knows nothing about sessions, cookies or tokens: each service supplies a
`CallerResolver` that turns a request into a `Caller` (or raises 401).

```bash
poetry run pytest tests -q    # unit tests
poetry run pytest itests -q   # integration tests: need TEST_DATABASE_URL (skipped without it)
poetry run ruff check . && poetry run mypy src
```
