# Case service

Internal-only service (port 8006) that owns the onboarding **case**: the case row, its customer
sites, the start values and identifiers recorded on it, the workflow init/start and the record
check, and the **onboarding settings** (the requirements of an onboarding case, below). Two callers, each
with its own key: the workflow runner (the case routes, and the read of the current settings) and the
staff API `bff-internal` (the settings admin routes); a route admits only the callers it names
(`@trusted_service_for`). It never reads the runner's inbox and never writes `onboard.user*` (that is
user-service).

Same layering as user-service: `routes/` -> `service.py` (logic and logging) -> `repository.py`
(all SQL), with `deps.py`, `guard.py`, `errors.py`, `config.py`, `db.py`, `callers.py`.
Every route is idempotent. Errors are `{"code", "message"}`.

Settings: `DATABASE_URL`, `CASE_SERVICE_TOKENS` (JSON `{"workflow-runner": "<24+ chars>", "bff-internal": "<24+ chars>"}`),
`ENABLE_DOCS`, `DB_POOL_SIZE`, `ONBOARDING_MAX_LOOKUP_BUDGET_SECONDS` (default 135: see below).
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

The onboarding settings routes hold no tenant data and never touch a case, so there is nothing to scope.
Every case route takes a bare `case_uid` or opportunity id and does not check that the caller may act for
the case's tenant. This is a decision, not an omission: the case routes are called only by the workflow
runner, which holds the case it is processing, and they carry no user identity to scope by. A new caller
of the case routes, or a case route that serves a user, must add a tenant check first. The settings routes
have a second caller, bff-internal (`@trusted_service_for`), which names the staff member in `X-Actor-Uid`. The service still refuses what would
corrupt data (an opportunity already held by another tenant, a primary user who is not an external
primary member of the case's tenant). Unhandled errors return the shared envelope
`{"error": {"code", "message", "reference"}}` (not `{"code", "message"}`).

## Onboarding settings (MPL-1081 / MPL-1082)

The settings that shape how an onboarding case starts change here, without a release. They are the case's
requirements, so this service owns them; the workflow runner is only a client of
`GET /onboarding-settings/current`. Code: `routes/onboarding_settings.py` -> `onboarding_settings_service.py` ->
`onboarding_settings_repository.py`; the document and its refusals are shared with the runner in
`packages/python/mckesson-onboard-shared-api/src/shared_api/onboarding_settings.py`; the table is
`config.onboarding_settings` (migration `OSET_0001`).

**The document** (`OnboardingSettings`, versioned: a save adds the next version, never edits one):
`required_fields` (the opportunity fields a case cannot start without), `lookups` (per source
`lexisnexis`, `hibcc`, `npi`, `dnb`: `enabled`, `timeout_seconds` 1-120, `max_attempts` 1-5,
`backoff_seconds` 0-300; D&B is off for Release 1 and has no adapter yet), `release_check`
(`sales_release_required`, `contact_email_check`: both must stay true) and `notification_mappings`
(a template key a workflow action names -> the `config.notification_template` key that sends). The
defaults (`DEFAULTS`, version 1) are what the runner had in code: the runner's retry is two tries of
60 s, so `backoff_seconds` defaults to 0.

Admin routes are for `bff-internal` and need `X-Actor-Uid`: the permission `configurator.access` is
read from the database for that person on every call (400 `actor_required` / `actor_invalid`, 403,
503 `permission_lookup_failed`), and every write is attributed to them.

| Route | Result |
|---|---|
| `GET /onboarding-settings/current` (runner or BFF, no actor) | `{"version_no", "settings"}`; the defaults as version 0 when there is no row |
| `GET /onboarding-settings` | everything in one read: `version_no`, `settings`, `freeze_from`, `frozen`, `held`, `rejection_reasons`, `core_data_fields`, `workflow_versions` |
| `PUT /onboarding-settings` (a `OnboardingSettings` body) | replaces the document; every section must be sent (a missing one is a 422, it would silently reset to its default). `201 {"state": "applied", "version_no", "changed_sections"}`, or `202 {"state": "held", "hold_reason": "after_freeze"}`, or `200 {"state": "unchanged", "unchanged": true}` (identical to the current one: no version) |
| `PATCH /onboarding-settings` | the sections named replace those of the current document (`lookups` merge by source **and by field**: a source named with only `timeout_seconds` keeps its other stored values); same results as PUT. Two patches at once are applied one after the other |
| `GET /onboarding-settings/history?limit&offset&include=log` | versions newest first with `status`, author, decider, `hold_reason`, `decision_reason` and `changed_sections` (names only); `include=log` adds the `config_change_log` rows of the settings tables (old/new values) |
| `GET /onboarding-settings/versions/{n}` | one version with its document (404 `version_not_found`) |
| `POST /onboarding-settings/held/{n}/release` | a held version becomes current, by a person other than its author (409 `same_person`, 409 `not_held`); it is validated again, and the older held versions are rejected (`superseded`) |
| `POST /onboarding-settings/held/{n}/reject` `{"reason"}` | a held version is refused |
| `GET`, `POST /onboarding-settings/rejection-reasons`, `PATCH .../{scope}/{code_key}` | `config.reason_code` (`scope` `cancel` or `hold`): add (409 `already_exists`) and rename; no delete, cases refer to them |
| `GET /onboarding-settings/core-data-fields`, `PATCH .../{field_key}` | the label, `lockable` and `inherit` of the fields the start event carries; key, type, writer and sensitivity are not editable (404 `field_not_found`) |
| `GET /onboarding-settings/workflow-versions` | each customer type and the published workflow version a new case starts on. Read only: it changes by publishing a workflow in the Configurator |

`?base_version_no=N` on PUT / PATCH makes a save conditional (409 `conflict` when the current version
is no longer N); saves are serialised in the database either way.

**Refusals** are 422 with a stable `code` and a message that names fields, sources or templates, never
values: `release_check_required` (either flag false), `intake_only_field` (a `config.data_field` the start
event does not carry, collected later: it would hold every case), `unknown_field`, `unknown_template`,
`lookup_exceeds_send_budget` (an enabled source whose `max_attempts` x `timeout_seconds` plus the waits
exceeds `ONBOARDING_MAX_LOOKUP_BUDGET_SECONDS`: the runner's send budget less 15 s), and `validation_error`.

**The freeze.** The parameter `onboarding_settings_freeze_from` (foundation, ISO date, seeded `2027-02-03`)
starts at 00:00 UTC on that day. From then a PUT / PATCH is stored `held` and changes nothing until
another person releases it. The rejection reasons and the core data fields are not versioned, so
after the freeze those writes are refused with 409 `frozen` instead. An unreadable date counts as
frozen.

The records check `POST /cases/{uid}/records/validate` is unchanged: it still takes `required_values`
from its caller. The runner now builds that list from the current settings (`required_fields`).

```bash
pnpm --filter @mckesson/case-service test        # unit tests
TEST_DATABASE_URL=... pnpm --filter @mckesson/case-service test:int   # needs a throwaway DB
```
