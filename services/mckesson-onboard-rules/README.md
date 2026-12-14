# onboard-rules

Rule service: CRUD, drafts, immutable versions, approval workflow, validation and audit trail for
the Rules Editor. FastAPI + SQLAlchemy + PostgreSQL. **Internal-only**: called by the MCP server
(`services/mckesson-onboard-mcp`) and the staff BFF over HTTP, never by a browser. Port **8006**. One code base:
`src/onboard_rules` (app `onboard_rules.main:app`).

## Database

The rules live in the **`config`** schema, the workflow engine's schema, created by
`packages/python/mckesson-onboard-db` (migration 0010), which owns it. This service does not create or
migrate any table; at startup `init_db()` fails if they are missing. Apply the migrations first
(`pnpm db:migrate` from the repo root).

| Table (config schema) | What the rule editor keeps in it |
| --- | --- |
| `rule` | One row per rule. `rule_key` is the rule id with `-` written as `_` |
| `rule_version` | One row per version. The open change is the highest `version_no` while it is not approved; `expression` holds the markdown, the parsed header, the effective date, the author and approver (user uids), and the review comments |
| `config_change_log` | The audit trail, keyed by a uuid derived from `rule_key` |

The service also reads `onboard.user` and the permission tables (through `mckesson_db.access`) to
decide who may do what. There is no SQLite fallback: `DATABASE_URL` is required in every
environment and must be PostgreSQL (the tests build their own in-memory database).

## Run

```
cd services/mckesson-onboard-rules
cp .env.local .env          # then set DATABASE_URL and ONBOARD_RULES_TOKENS
docker compose up -d db     # Postgres 16 on :5434 (or use your own database)
poetry install --no-root
pnpm dev                    # uvicorn onboard_rules.main:app --app-dir src --port 8006
```

Docs (`/docs`) are off unless `ONBOARD_RULES_ENABLE_DOCS=true`, which is allowed only with
`ENVIRONMENT=local`. Test: `poetry run pytest` (no database needed).

Docker: build from the **repo root** (the service uses the shared `mckesson_db` and `authz_core`
packages): `docker build -f services/mckesson-onboard-rules/Dockerfile -t mckesson/onboard-rules:local .`

## Environment

| Variable | Meaning |
| --- | --- |
| `ENVIRONMENT` | `local` relaxes docs and sample-rule seeding. **Unset counts as production** |
| `DATABASE_URL` / `ONBOARD_RULES_DATABASE_URL` | PostgreSQL URL (required; the second wins) |
| `ONBOARD_RULES_TOKENS` | JSON map of calling service to its own key, 24+ characters each: `{"onboard-mcp":"<key>","bff-internal":"<key>"}`. Required outside local. Unset (local) refuses every call except `/health` |
| `ONBOARD_RULES_SEED_ON_START` | Local only: load the sample rules when `config.rule` is empty. Needs an active internal user other than the system user |
| `ONBOARD_RULES_ENABLE_DOCS` | Local only: serve `/docs`, `/redoc`, `/openapi.json` |

## Authorization (ADR-0007)

Deny by default. Every route declares itself with `authz_core`, and the app does not start with an
undeclared one.

1. **The calling service**: it sends its own key in `X-Service-Token`. Keys are compared in
   constant time against every configured key; no key configured, or a wrong one, is a 401. Each
   route names the callers it admits (`@trusted_service_for`): `onboard-mcp` and `bff-internal`
   for everything except **approve and reject, which only `bff-internal` may call** (Claude, through
   the MCP server, can never approve).
2. **The person**: the caller has signed the person in and sends their user uid in `X-Actor-Uid`.
   The service reads that user's permission codes from the database on every call. No header is a
   400; an unknown, disabled or non-staff user, or a missing permission, is a 403; a failed lookup
   is a 503 (never an allow). A role in a header is not read.

| Route | Permission (any of) |
| --- | --- |
| `GET /health` | public |
| `GET /rules`, `GET /rules/{id}`, `/versions`, `/audit`, `POST /rules/validate*`, `GET /catalog` | `rules.edit`, `rules.review` |
| `POST /rules`, `PUT`, `DELETE /rules/{id}`, `POST /rules/{id}/submit` | `rules.edit` |
| `POST /rules/{id}/approve`, `POST /rules/{id}/reject` | `rules.review` |

`rules.edit` exists already (migration 0008, held by `portal.admin`). **`rules.review` is proposed**:
no migration creates or maps it yet, so until one does nobody can approve (deny by default).

Separation of duties compares user uids: the author recorded on a change is the actor's uid, and a
reviewer whose uid equals the change's author (or the account that opened it) is refused, however
they are named. An actor with no active internal `onboard.user` row is refused; there is no
fallback to the system user.

## Endpoints

| Method and path | What it does |
|---|---|
| `POST /rules` | Create a draft from a rule file (`{"content": "..."}`) |
| `GET /rules` | List, paginated: `page`, `page_size` (max 100), `status`, `q` |
| `GET /rules/{id}` | Fetch a rule (latest text, status, current version) |
| `PUT /rules/{id}` | Update the draft. On an approved rule it starts a new revision |
| `DELETE /rules/{id}` | Delete a draft. A revision is discarded back to the approved text |
| `POST /rules/{id}/submit` | Submit for approval (`{"reason"}`); blocked by check errors |
| `POST /rules/{id}/approve` | Reviewer, via the BFF. `{"effective_date", "comment"}`; creates the next version |
| `POST /rules/{id}/reject` | Reviewer, via the BFF. `{"reason"}` required |
| `GET /rules/{id}/versions` | Approved versions, newest first |
| `GET /rules/{id}/audit` | Who (user uid), what, when, why |
| `POST /rules/validate` | All checks |
| `POST /rules/validate/syntax` | File reads; every value fits its type |
| `POST /rules/validate/conflicts` | Contradicting examples; overlap with other rules |
| `POST /rules/validate/completeness` | Unknown or undeclared facts/outcomes/lists, too few examples |
| `POST /rules/validate/quality` | Boundary examples, uncovered outcomes, missing fallback |
| `GET /catalog` | Data catalog: facts and outcomes a rule may use |
| `GET /health` | Service and database status (public) |

Validation body: `{"content": "...", "rule_id": "optional"}`. Result: `valid`, `errors[]`,
`warnings[]` (each with `category`, `section`, plain-language `message`), `checks_run`. Errors block
submit and approve; warnings do not. Rule files are limited to 200,000 characters, notes and
reasons to 4,000.

Errors use the standard envelope (ADR-0005): `{"error": {"code", "message", "reference",
"issues": [...]}}` with 400, 401, 403, 404, 409, 422 or 503; `reference` is the request id (also the
`x-request-id` header).

## Workflow rules

- `draft` -> `submitted` -> `approved` or `rejected`. A rejected rule is edited (back to `draft`) and resubmitted.
- A submitted rule cannot be edited. Only the draft's author can edit, delete or submit it.
- Nobody reviews their own change. The checks run again at approval.
- Approval writes version N+1 with the version and effective date set in the file header by the server.
- Every action writes `config.config_change_log`. Its row uid is derived from the rule key, so the trail survives a deleted draft.

## Layout

`domain/` catalog, rule file format and checks (pure Python, no web or DB). `models.py` tables.
`service.py` all business logic. `routers/` HTTP only. `schemas.py` the contract. `guard.py` the
service-key resolver, `callers.py` the services that may call, `permissions.py` the permission
codes, `deps.py` the acting person. `seed/` 14 sample rules. `FORMAT.md` documents the rule file
format.

## Not done yet

`poetry.lock` must be regenerated (`poetry lock`) after the dependency change; the migration that
creates `rules.review`; per-person authentication of the MCP caller (see `services/mckesson-onboard-mcp`).

## Permissions: a dependency to settle before use

Writing a rule needs `rules.edit` (created by migration 0008) and approving or rejecting needs
`rules.review` (created by `RULE_0001`). **No role holds either at the head**: `ROLE_0001` removed
every role-permission mapping until the permission matrix is signed off, so until it maps these two
codes the service answers 403 to everyone. (The tests in `test_permission_matrix.py` that expect
`portal.admin` to hold `rules.edit` check the database as it was at migration 0011, not the head.)
The author and the reviewer must still be different people whatever roles the matrix gives
(checked by user id in the service and by the database).
