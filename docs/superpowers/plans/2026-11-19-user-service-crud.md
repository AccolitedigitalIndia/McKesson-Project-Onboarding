# User Service CRUD Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An internal-only FastAPI service, `services/user-service`, that creates, lists, reads, updates, soft-deletes and re-enables users in the shared `onboard` schema.

**Architecture:** Thin FastAPI routes call a `UserRepository` that holds all SQLAlchemy (async, one transaction per request). Models and engine come from `mckesson_db` (path dependency). The database enforces its own rules; an error mapper turns constraint names into 409/422/404.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2.1 async + asyncpg, pytest + pytest-asyncio, httpx, Poetry, PostgreSQL.

**Spec:** `docs/superpowers/specs/2026-11-19-user-service-crud-design.md`

## Global Constraints

- Service lives in `services/user-service`, port 8003, package `app` under `src/` (same layout as `services/example-service`).
- `DATABASE_URL` required; startup fails fast if missing. The service never imports Alembic and never runs migrations.
- `mckesson-db` consumed as Poetry path dependency `../../packages/python/db-migrations`; Docker build context is the repo root.
- PATCH may change only `display_name`, `email`, `status`. Never `tenant_uid` or `user_type` (unknown fields rejected with 422: `extra="forbid"`).
- DELETE = soft delete (`status='disabled'`), idempotent, 204. No hard delete anywhere.
- Internal users default `tenant_uid` to `INTERNAL_TENANT_UID`.
- Creating an external user also inserts `user_addon_info` (`okta_login`=email, `sync_state='pending'`) in the same transaction.
- Optional header `X-Actor-Uid` fills `created_by`/`updated_by`; invalid UUID → 422; absent → null.
- Never log email or display name. No SQL/driver text in responses.
- Error body: `{"code": str, "message": str}`.
- List: `limit` 1..100 default 50, `offset` ≥ 0, order `created_at, uid`; envelope `{items, total, limit, offset}`.
- Tests only under `services/user-service/tests/` (`unit/`, `integration/`). Integration needs `TEST_DATABASE_URL`, skipped when unset, and the DB name must contain "test" and differ from `DATABASE_URL`.
- Ruff + mypy clean; commit messages short, no attribution trailers; do not push.

## Review Focus

1. Email with different case / surrounding whitespace (`" A@X.com "`): stored trimmed; filter is case-insensitive.
2. `PATCH {}` (empty body): 422, not a silent no-op write.
3. `PATCH` with `tenant_uid` or `user_type`: 422.
4. Malformed `uid` path (`/users/abc`): 422, not 500.
5. Two concurrent creates / a DB constraint hit mid-request: clean 409/422 and the session is rolled back (next request works).

## File Structure

```
services/user-service/
  pyproject.toml, poetry.lock, package.json, Dockerfile, .dockerignore, README.md
  src/app/
    main.py        app factory, lifespan (engine), /health, error handlers
    config.py      Settings from env (DATABASE_URL, pool size)
    db.py          engine + session factory in app.state, get_session dependency
    deps.py        get_actor_uid (X-Actor-Uid), get_repository
    errors.py      ApiError + map_integrity_error + handlers
    schemas.py     UserCreate, UserUpdate, UserOut, AddonInfoOut, UserPage
    repository.py  UserRepository (all SQLAlchemy)
    routes/users.py
  tests/
    conftest.py    integration marker/skip, throwaway-DB guard, migrated DB, client fixture
    unit/          test_config.py, test_errors.py, test_schemas.py, test_routes.py (fake repository)
    integration/   test_create_get.py, test_list.py, test_update_delete.py
```

---

### Task 1: Scaffold, config, health, test harness

**Files:**
- Create: `pyproject.toml`, `package.json`, `src/app/{__init__,main,config,db}.py`, `tests/{__init__,conftest}.py`, `tests/unit/{__init__,test_config}.py` (all under `services/user-service/`)
- Modify: `bitbucket-pipelines.yml` (ruff path + mypy + pytest lines, in Task 6)

**Interfaces:**
- Produces: `Settings(database_url: str, pool_size: int = 5)` via `get_settings() -> Settings` (raises `RuntimeError("DATABASE_URL is required")` if unset); `create_app(settings: Settings | None = None) -> FastAPI`; `app.state.session_factory: async_sessionmaker[AsyncSession]`; `async def get_session(request: Request) -> AsyncIterator[AsyncSession]` (commit on success, rollback on exception); fixtures `client` (httpx `AsyncClient` on ASGI transport against a migrated throwaway DB, marker `integration`) and `database_url`.

- [ ] **Step 1: Write failing tests** in `tests/unit/test_config.py`: `test_missing_database_url_fails_fast` (monkeypatch delenv, `get_settings()` raises RuntimeError), `test_reads_database_url`, and in `tests/unit/test_health.py::test_health` (`GET /health` → 200 `{"status":"ok","version":"0.1.0"}` using an app built with a dummy URL; engine is lazy so no connection).
- [ ] **Step 2: Run** `cd services/user-service && poetry run pytest tests/unit -v` → FAIL (imports missing).
- [ ] **Step 3: Implement** the files. `pyproject.toml` mirrors example-service plus deps `mckesson-db = {path = "../../packages/python/db-migrations", develop = true}`, `pydantic>=2.10`, `email-validator>=2.0`; dev: ruff, mypy, pytest, pytest-asyncio, httpx. `db.py` builds the engine with `mckesson_db.create_db_engine` and `create_session_factory` in a FastAPI lifespan; dispose on shutdown. `package.json`: `dev` (uvicorn port 8003 `--env-file .env`) and `test` scripts like `bff-internal`.
- [ ] **Step 4: conftest.py**: `pytest_collection_modifyitems` marks paths under `tests/integration` and skips them without `TEST_DATABASE_URL`; `database_url` session fixture asserts the throwaway-DB guard (name contains "test", ≠ `DATABASE_URL`), runs `alembic -c <repo>/packages/python/db-migrations/alembic.ini upgrade head` with `DATABASE_URL` set to the test URL via subprocess (lazy, not autouse); `clean_users` autouse-for-integration fixture truncates `onboard."user"` (CASCADE) between tests but keeps the seeded tenant; `client` builds `create_app(Settings(database_url=...))` inside `LifespanManager`-free ASGI transport (call lifespan via `async with app.router.lifespan_context(app)`).
- [ ] **Step 5: Run** `poetry install && poetry run pytest tests/unit -v` → PASS; `poetry run ruff check . && poetry run mypy src` clean.
- [ ] **Step 6: Commit** `git add services/user-service && git commit -m "Scaffold user-service"`

### Task 2: Schemas, errors, dependencies

**Files:** Create `src/app/{schemas,errors,deps}.py`, `tests/unit/{test_schemas,test_errors}.py`.

**Interfaces:**
- Produces:
  - `UserCreate(user_type: UserType, tenant_uid: UUID | None, email: EmailStr, display_name: str(min 1, max 200))` — `email` stripped; `model_validator`: external requires `tenant_uid`; internal defaults it to `INTERNAL_TENANT_UID`. `extra="forbid"`.
  - `UserUpdate(display_name: str | None, email: EmailStr | None, status: UserStatus | None)`, `extra="forbid"`, validator rejects all-None (empty patch).
  - `UserOut` (`from_attributes`): `uid, user_type, tenant_uid, email, display_name, status, last_login_at, created_at, updated_at, created_by, updated_by, addon_info: AddonInfoOut | None`; `AddonInfoOut(okta_login, okta_status, sync_state, last_synced_at)` (no `sync_error`).
  - `UserPage(items: list[UserOut], total: int, limit: int, offset: int)`.
  - `class ApiError(Exception)(status_code: int, code: str, message: str)`; `map_integrity_error(exc: IntegrityError) -> ApiError` keyed on the constraint name found in `exc.orig` (`user_idp_uk`→409 `idp_conflict`; `user_tenant_fk`→422 `tenant_mismatch`; `user_type`/`user_status`/`user_idp_pair` check names→422 `invalid_user`; anything else→500 `database_error` with a generic message); `register_error_handlers(app)` for `ApiError` and `RequestValidationError` (→ the same `{code, message}` body, code `validation_error`, message must not echo input values).
  - `get_actor_uid(x_actor_uid: Annotated[UUID | None, Header()] = None) -> UUID | None`.
- [ ] **Step 1: Failing tests:** `test_internal_defaults_tenant`, `test_external_requires_tenant`, `test_email_is_trimmed`, `test_update_rejects_empty`, `test_update_rejects_tenant_uid` (and `user_type`), `test_user_out_hides_sync_error`, `test_map_integrity_error_idp_conflict_is_409`, `test_map_integrity_error_unknown_is_500_generic` (message contains no SQL), `test_validation_error_body_does_not_echo_email`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS, ruff/mypy clean.
- [ ] **Step 5: Commit** `Add user schemas and error mapping`

### Task 3: Create and get (repository, routes)

**Files:** Create `src/app/repository.py`, `src/app/routes/{__init__,users}.py`, `src/app/deps.py` (extend: `get_repository(session) -> UserRepository`), `tests/unit/test_routes.py`, `tests/integration/test_create_get.py`; Modify `main.py` (include router).

**Interfaces:**
- Consumes: Task 1 `get_session`, Task 2 schemas/errors/`get_actor_uid`.
- Produces: `UserRepository(session)` with `async create(data: UserCreate, actor: UUID | None) -> User` (flush + refresh; for external also adds `UserAddonInfo`; returns the user with `addon_info` loaded via `selectinload`), `async get(uid: UUID) -> User | None` (loads `addon_info`); routes `POST /users` → 201 `UserOut` + `Location`, `GET /users/{uid}` → 200 / 404 `{"code":"not_found"}`.
- [ ] **Step 1: Failing unit tests** (`FakeRepository` injected through `app.dependency_overrides[get_repository]`): `test_post_returns_201_and_location`, `test_get_unknown_uid_is_404`, `test_get_malformed_uid_is_422`, `test_post_passes_actor_header_to_repository`, `test_post_invalid_actor_header_is_422`.
- [ ] **Step 2: Failing integration tests:** `test_create_internal_defaults_to_mckesson_tenant`, `test_create_external_creates_pending_addon_info`, `test_create_external_on_internal_tenant_is_422`, `test_create_internal_on_other_tenant_is_422`, `test_create_unknown_tenant_is_422`, `test_created_by_set_from_actor_header`, `test_email_roundtrip_and_trimmed`, `test_response_has_no_sync_error`, `test_session_usable_after_constraint_error` (a failing POST followed by a good POST returns 201).
- [ ] **Step 3: Run** `poetry run pytest tests/unit -v` and `TEST_DATABASE_URL=<throwaway> poetry run pytest tests/integration -v` → FAIL.
- [ ] **Step 4: Implement.** Route catches `IntegrityError` from `repository.create` flush and raises `map_integrity_error(exc)`; the session dependency rolls back.
- [ ] **Step 5: Run both suites** → PASS; ruff/mypy clean.
- [ ] **Step 6: Commit** `Add create and get user endpoints`

### Task 4: List with filters and paging

**Files:** Modify `repository.py`, `routes/users.py`; Create `tests/integration/test_list.py`; extend `tests/unit/test_routes.py`.

**Interfaces:**
- Consumes: Task 3 repository/router.
- Produces: `async UserRepository.list(*, tenant_uid: UUID | None, user_type: UserType | None, status: UserStatus | None, email: str | None, limit: int, offset: int) -> tuple[list[User], int]` (email filter compares `lower(email) = lower(:email)`, uses the existing index); `GET /users` → `UserPage`.
- [ ] **Step 1: Failing tests:** unit `test_list_limit_over_100_is_422`, `test_list_negative_offset_is_422`, `test_list_bad_status_is_422`; integration `test_list_returns_total_and_page`, `test_list_paging_is_stable_order`, `test_filter_by_tenant_type_status`, `test_email_filter_is_case_insensitive`, `test_list_empty_returns_empty_items`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (two queries: count + page). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add list users endpoint`

### Task 5: Update, soft delete, enable

**Files:** Modify `repository.py`, `routes/users.py`; Create `tests/integration/test_update_delete.py`; extend unit routes tests.

**Interfaces:**
- Produces: `async UserRepository.update(uid, changes: dict[str, object], actor: UUID | None) -> User | None`, `async set_status(uid, status: UserStatus, actor) -> User | None` (None = not found); routes `PATCH /users/{uid}` (200), `DELETE /users/{uid}` (204, idempotent), `POST /users/{uid}/enable` (200).
- [ ] **Step 1: Failing tests:** unit `test_patch_empty_body_is_422`, `test_patch_tenant_uid_is_422`, `test_patch_unknown_uid_is_404`, `test_delete_unknown_uid_is_404`; integration `test_patch_changes_fields_and_updated_by`, `test_patch_moves_updated_at_not_created_at`, `test_patch_email_to_existing_value_allowed` (documents the known no-uniqueness gap), `test_delete_sets_disabled_and_keeps_row`, `test_delete_twice_is_204_both_times`, `test_enable_restores_active`, `test_deleted_user_still_gettable_and_listed_as_disabled`, `test_delete_keeps_addon_info`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (`UPDATE … RETURNING` or load-modify-flush; `updated_by` set only when the header is present). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add update, delete and enable user endpoints`

### Task 6: Docker, pipeline, docs, local verification

**Files:** Create `services/user-service/{Dockerfile,.dockerignore,README.md}`; Modify `bitbucket-pipelines.yml`, root `README.md` (service table / commands) if it lists services.

- [ ] **Step 1: Dockerfile** copied from `example-service`, repo-root build context like `bff-customer`: install deps with `--no-root`, copy `services/user-service/src` and `packages/python/db-migrations/src` (`PYTHONPATH=/app/db-src`), non-root uid 1001, port 8003. Verify `docker build -f services/user-service/Dockerfile -t mckesson/user-service:local .` succeeds and the image's `/health` answers.
- [ ] **Step 2: Pipeline:** add `services/user-service` to the ruff line, a `mypy src` line, and a pytest unit line.
- [ ] **Step 3: README:** endpoints table, env vars, how to run tests (unit, integration with `TEST_DATABASE_URL`), the three flagged gaps.
- [ ] **Step 4: Local end-to-end:** start a throwaway Postgres (`mckesson_user_test`), `pnpm db:migrate` against it, run the whole unit + integration suite (expect all pass, 0 skipped), then run the service and exercise create → list → patch → delete → enable with `curl`.
- [ ] **Step 5: Gate:** `ruff check`, `ruff format --check`, `mypy src`, and root `pnpm verify` pieces that touch this folder → clean.
- [ ] **Step 6: Commit** `Add user-service Docker image, pipeline and docs`. Do not push.

---

## Self-review

- **Spec coverage:** every endpoint (T3–T5), filters/paging (T4), soft delete + enable (T5), addon info (T3), tenant defaults (T2/T3), error mapping (T2), actor header (T2/T3), Docker + pipeline (T6), tests folder + guard (T1). Non-goals have no tasks. Okta, auth, k8s manifest intentionally absent.
- **Types:** `UserRepository` methods and schema names are the same in every task.
- **Proportion:** signatures and test names only; bodies are left to the implementer.
