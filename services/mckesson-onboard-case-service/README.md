# Case service

Internal-only service (port 8006) that owns the onboarding **case**: the case row, its customer
sites, the start values and identifiers recorded on it, the workflow init/start and the record
check. Only the workflow runner calls it (`@trusted_service_for(WORKFLOW_RUNNER)`). It never
reads the runner's inbox and never writes `onboard.user*` (that is user-service).

Same layering as user-service: `routes/` -> `service.py` (logic and logging) -> `repository.py`
(all SQL), with `deps.py`, `guard.py`, `errors.py`, `config.py`, `db.py`, `callers.py`.
Every route is idempotent. Errors are `{"code", "message"}`.

Settings: `DATABASE_URL`, `CASE_SERVICE_TOKENS` (JSON `{"workflow-runner": "<24+ chars>"}`),
`ENABLE_DOCS`, `DB_POOL_SIZE`.
It runs no migrations (the db-migrate image owns the schema).

## Routes

All need `X-Service-Token` (the workflow runner's key). Writes are attributed to the system user (no `X-Actor-Uid`). Every
route is idempotent. Errors are `{"code", "message"}` (a validation failure is 422
`validation_error` naming fields, never values). A malformed uid in the path is 422.
`KEY` = `^[a-z0-9_]+$`, at most 60 characters.

| Route | Request body | Success | Errors |
|---|---|---|---|
| `POST /cases` | `{"tenant_uid": uuid, "opportunity_id": str(1..100), "customer_type": KEY}` | `201` `{"case_uid", "tenant_uid", "created": true}`; the opportunity already has a case: `200` `{... "created": false}` | 422 `unknown_customer_type`, 422 `tenant_not_found` (no such tenant, or not an external one), 409 `no_workflow`, 409 `opportunity_in_other_tenant` (the opportunity has a case in another tenant; the body carries no ids) |
| `GET /cases/by-opportunity/{opportunity_id}` | - | `200` `{"case_uid", "tenant_uid"}` | 404 `case_not_found` |
| `GET /cases/{uid}` | - | `200` `{"case_uid", "tenant_uid", "opportunity_id", "primary_user_uid": uuid\|null, "status"}` | 404 `case_not_found` |
| `PUT /cases/{uid}/primary-user` | `{"user_uid": uuid}` | `200` the case summary (as `GET /cases/{uid}`) | 404 `case_not_found`, 422 `user_not_in_tenant` (the user is not a member of the case's tenant, or does not exist), 422 `user_not_external`, 422 `user_not_primary` (must be an external user marked `is_primary` in `user_addon_info`) |
| `PUT /cases/{uid}/owner` | `{"user_uid": uuid}` | `200` `{"case_uid", "owner_user_uid", "previous_owner_user_uid": uuid\|null}`. The specialist who owns the case; it replaces the earlier owner, the same one again changes nothing. The runner checks with user-service that the user may own it; this route only checks the user is an active internal user | 404 `case_not_found`, 422 `owner_not_allowed` |
| `PUT /cases/{uid}/accounts` | `{"accounts": [{"key": KEY, "name": str, "parent": KEY\|null, "salesforce_id": str\|null, "address": object\|null, "dea_number": str\|null, "license_state": str\|null, "license_type": str\|null}], "source_system": KEY = "salesforce"}`; exactly one entry without `parent`, unique keys, a child's parent is that entry | `200` `{"accounts_created": int, "accounts": int}` (a repeat: `accounts_created` 0). Also writes each Salesforce id to `external_ref` and each site's values (source `sales`) | 404 `case_not_found`, 409 `salesforce_id_in_use` (nothing is made), 422 `invalid_site_value` |
| `PUT /cases/{uid}/start-values` | `{"values": {KEY: any}, "source": "sales" (a `ValueSource`), "source_system": KEY = "salesforce"}` | `200` `{"values_recorded": int}`. Baseline: a field with a value is left alone | 404 `case_not_found`, 422 `invalid_values` (keys only) |
| `PUT /cases/{uid}/identifiers` | `{"identifiers": {"npi": str(1..100)}, "source_system": KEY = "salesforce", "status": "unverified"\|"verified" = "unverified"}` | `200` `{"identifiers_recorded": int}` | 404 `case_not_found`, 422 `identifier_not_allowed` (any type but `npi`) |
| `PUT /cases/{uid}/external-refs` | `{"system": KEY, "id": str(1..100)}` | `204` | 404 `case_not_found` |
| `POST /cases/{uid}/workflow/init` | - | `204` (makes the parent account from the tenant if none was put) | 404 `case_not_found` |
| `POST /cases/{uid}/workflow/start` | - | `204` (stamps `started_at`) | 404 `case_not_found` |
| `POST /cases/{uid}/records/validate` | `{"required_values": [KEY], "required_identifiers": [KEY]}` (both default `[]`) | `200` `{"problems": [code]}` in this order: `parent_account_missing`, `site_salesforce_id_missing`, `<key>_missing` for each missing value, then for each missing identifier. Read-only. The user checks (`contact_user_missing`, `primary_user_conflict`) are the runner's, from user-service | 404 `case_not_found` |


Limits: `address` at most 20 keys and 4096 characters as JSON; `values` at most 200 keys and 65536
characters as JSON (422 `validation_error`).

## Tenant scoping (ADR-0008): the runner is trusted

Every route takes a bare `case_uid` or opportunity id and does not check that the caller may act for
the case's tenant. This is a decision, not an omission: the workflow runner is the only caller, it
holds the case it is processing, and the service has no user identity to scope by. A second caller,
or a route that serves a user, must add a tenant check first. The service still refuses what would
corrupt data (an opportunity already held by another tenant, a primary user who is not an external
primary member of the case's tenant). Unhandled errors return the shared envelope
`{"error": {"code", "message", "reference"}}` (not `{"code", "message"}`).

```bash
pnpm --filter @mckesson/case-service test        # unit tests
TEST_DATABASE_URL=... pnpm --filter @mckesson/case-service test:int   # needs a throwaway DB
```
