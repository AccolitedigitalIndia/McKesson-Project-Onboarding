# onboard-rules

Rule service: CRUD, drafts, immutable versions, approval workflow, validation and audit trail.
FastAPI + SQLAlchemy + PostgreSQL (SQLite fallback for local dev). Internal-only: called by the MCP server / BFF over HTTP, port **8004**.

## Run

```
cd services/onboard-rules
poetry install --no-root
poetry run uvicorn onboard_rules.main:app --reload --app-dir src --port 8004   # or: pnpm dev
```

Docs: http://127.0.0.1:8004/docs. With no database configured it uses `onboard_rules.db` (SQLite) and loads 14 sample rules on first start. For PostgreSQL set `ONBOARD_RULES_DATABASE_URL` (see `.env.example`).

Test: `poetry run pytest`

## Identity (placeholder)

Callers send `X-Actor: alex` and `X-Actor-Role: author|reviewer`. Approve and reject need `reviewer`. This is the single place to swap in real auth (`deps.py`).

## Endpoints

| Method and path | What it does |
|---|---|
| `POST /rules` | Create a draft from a rule file (`{"content": "..."}`) |
| `GET /rules` | List, paginated: `page`, `page_size` (max 100), `status`, `q` |
| `GET /rules/{id}` | Fetch a rule (latest text, status, current version) |
| `PUT /rules/{id}` | Update the draft. On an approved rule it starts a new revision |
| `DELETE /rules/{id}` | Delete a draft. A revision is discarded back to the approved text |
| `POST /rules/{id}/submit` | Submit for approval (`{"reason"}`); blocked by check errors |
| `POST /rules/{id}/approve` | Reviewer. `{"effective_date", "comment"}`; creates the next version |
| `POST /rules/{id}/reject` | Reviewer. `{"reason"}` required |
| `GET /rules/{id}/versions` | Approved versions, newest first |
| `GET /rules/{id}/audit` | Who, what, when, why |
| `POST /rules/validate` | All checks |
| `POST /rules/validate/syntax` | File reads; every value fits its type |
| `POST /rules/validate/conflicts` | Contradicting examples; overlap with other rules |
| `POST /rules/validate/completeness` | Unknown or undeclared facts/outcomes/lists, too few examples |
| `POST /rules/validate/quality` | Boundary examples, uncovered outcomes, missing fallback |
| `GET /catalog` | Data catalog: facts and outcomes a rule may use |
| `GET /health` | Service and database status |

Validation body: `{"content": "...", "rule_id": "optional"}`. Result: `valid`, `errors[]`, `warnings[]` (each with `category`, `section`, plain-language `message`), `checks_run`. Errors block submit and approve; warnings do not.

Errors come back as `{"error": {"code", "message", "issues": [...]}}` with 401, 403, 404, 409 or 422.

## Workflow rules

- `draft` -> `submitted` -> `approved` or `rejected`. A rejected rule is edited (back to `draft`) and resubmitted.
- A submitted rule cannot be edited. Only the draft's author can edit, delete or submit it.
- Nobody reviews their own change. The checks run again at approval.
- Approval writes version N+1 into `rule_versions` (insert-only) with the version and effective date set in the file header by the server, then removes the draft.
- Every action writes `rule_audit_log`. The log has no foreign key, so it survives a deleted draft.

## Layout

`domain/` catalog, rule file format and checks (pure Python, no web or DB). `models.py` tables. `service.py` all business logic. `routers/` HTTP only. `schemas.py` the contract. `seed/` 14 sample rules.

`domain/catalog.py` and `domain/format.py` came from the retired `rules-editor` service. `FORMAT.md` documents the rule file format.

## Not done yet

Alembic migrations (tables are created with `create_all`; add migrations before the first PostgreSQL deploy), real authentication, `poetry.lock`.
