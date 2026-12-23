# ADR-0013: The onboarding settings live in case-service

- **Status:** Proposed (MPL-1081, MPL-1082)
- **Date:** 2026-12-23
- **Scope:** which service stores and changes the onboarding settings, and what that means for the
  `config` schema and for case-service's callers.

## 1. Context

- The configurator-service owns the `config` schema: it is where a workflow is drafted, approved
  and published. A published workflow version never changes.
- The onboarding settings (required opportunity fields, per-source lookup settings, the release
  check, notification mappings) are different: one versioned document that staff change without a
  release, with a history, a conditional save, and a freeze after 2027-02-03 that holds a save for a
  second person.
- The runner needs the current document on every evaluation, and the staff console needs to read
  and change it.

## 2. Decision

1. case-service owns the settings API (`/onboarding-settings`). It writes `config.onboarding_settings`
   (the versions), `config.reason_code` (rejection reasons) and `config.data_field` (label,
   `lockable`, `inherit` of the core data fields), and records each change in
   `config.config_change_log` in the same transaction as the change.
2. The runner is a client (`GET /onboarding-settings/current`, cached) and `bff-internal` is a
   second caller of case-service, for the staff console only. Each has its own key; a staff call
   names the person in `X-Actor-Uid` and case-service reads that person's permission
   (`configurator.access`) from the database on every call.
3. Every write route carries `@audited` (ADR-0012), so the change is also in the append-only
   `audit.audit_log`.
4. The published workflow version per customer type stays read only here: it changes by publishing
   in the Configurator.

## 3. Consequences

- Reason-code and data-field edits made here do not go through the Configurator's draft flow. The
  tables are written only by the routes above, which validate the change themselves (unknown or
  intake-only field, release check, send budget) and refuse after the freeze.
- case-service's database role needs write access to those three tables and to `audit.audit_log`.
- A held settings version records the version it was saved on. It can be released only while that
  version is still current; otherwise the release is a 409 `base_changed` and the held version is
  rejected and saved again, so a release can never silently undo another.
- If the Configurator later takes over these tables, only the routes move; the document and the
  runner's client stay as they are.
