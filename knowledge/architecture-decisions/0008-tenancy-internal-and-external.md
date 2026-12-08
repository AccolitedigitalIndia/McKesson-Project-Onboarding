# ADR-0008: Tenancy for internal staff and external customers

- **Status:** Proposed. Stage 1 (the tenant model, branch `MultiTenancyForInternalStaff`, to merge into `dev`) is built but not yet merged; stage 2 (cases and tasks carry
  an owning tenant, and the worker filters by it, on `wf-engine/impl`) is built for the worker's
  task routes and event door; the engine-backed case list for My Queue (needs PR 40) is not.
- **Date:** 2026-12-08
- **Scope:** who belongs to which tenant, and which tenants' data a caller may see. **Out of scope:**
  what a caller may do (roles and permission codes, ADR-0007) and the customer web app's choice of an
  active customer (not built).

## 1. Context

- Until now there was one internal tenant (McKesson) and every staff member sat in it. External users
  belonged to customer tenants.
- The requirement is wider: an internal user can belong to several internal tenants, an external
  primary user can belong to several customer tenants, and both see the cases and tasks of the tenants
  they belong to. One tenant, the super tenant, sees the data of every tenant.

## 2. Decision

1. **D1: tenant kinds.** A tenant is internal (McKesson, or a group inside it) or external (a customer).
   A user belongs to tenants of its own type only (`user_tenant_check_type`, migration 0005).
2. **D2: reserved internal tenants** (migration `MTIS_0001`): McKesson (`...010000`, the super tenant, moved from `...0001` by the same migration),
   Provider Solutions (`...020000`, code `PS`, owns the cases of phase 1 and is the default home of new
   staff) and SES (`...030000`, reserved, no members yet). The database refuses to delete, renumber or
   disable them. More internal tenants can be added.
3. **D3: only a primary external user can belong to several tenants.** A trigger on `user_tenant`
   refuses a second tenant for a non-primary external user; the `UNASSIGNED` placeholder does not count.
   A trigger on `user_addon_info` refuses to clear `is_primary` while the user has several tenants.
4. **D4: the visibility rule.** A member of the super tenant sees every tenant. Another internal user
   sees the cases whose owning tenant is one of theirs. An external user sees the cases of the customer
   tenants they belong to. No tenants means nothing is visible, never "no filter".
   `mckesson_db.access.tenant_scope` is the one function that says so.
5. **D5: viewing is not acting.** Being in the super tenant gives visibility only. What a person may do
   comes from their roles, read on every call (ADR-0007). A staff member's roles are added together over
   every internal tenant they belong to.
6. **D6: only an administrator adds a member.** The admin proxy of `bff-internal` (`roles.manage`) is the
   only way to add or remove a membership. Adding or removing a member of the super tenant is logged by
   `user-service` as `super_tenant_member_added` / `super_tenant_member_removed`, with the actor.
7. **D7: the tenants come from the database.** The staff access responses list the person's tenants
   (`code`, `name`) and `is_super`. No code compares a tenant name to a string.

## 3. Open items

- **Phase 1 assumption.** Provider Solutions is the only group that owns cases and holds new staff
  (`TODO` in `user-service` `schemas.py` / `access_schemas.py`). Make the default configurable when more
  internal tenants are in use.
- **Existing staff stay in the McKesson tenant**, so they are all super users. Nobody was removed from it,
  because no environment has staff beyond the administrators. Revisit before real staff are added.
- **Stage 2 (worker).** Migration `WFE_0002` adds `runtime.onboarding_case.owning_tenant_uid` (NOT NULL,
  an internal tenant, set to Provider Solutions at intake with a `TODO`). The worker is internal:
  only a BFF holding the shared service token reaches it, and the BFF works out the person's tenants
  from the database on every request and sends them in `X-Tenant-Scope` (comma-separated uuids). The
  worker applies `tenant_scope` to them: `GET /tasks` lists the tasks of cases the tenants own;
  `POST /tasks/{id}/approve` answers 404 for a task outside the scope (the same as for a missing one);
  `POST /events` refuses (404) a person's event about a case outside the scope, while a system caller
  (Salesforce, Okta) sends no scope and is not scoped. **No header means no tasks, never all of
  them.** The header is trusted like the token: it is not a signed claim, so the worker must stay
  unreachable from outside. Not yet scoped: `POST /documents/upload`, `POST /outbox/{id}/retry` and
  the test runner's own API (a dev tool, which sends the super tenant). The `bff-internal` client
  that sends the header arrives with the engine-backed case list (item 21, after PR 40).
- **`bff-customer`** still resolves one customer per user (the oldest membership). A primary user in
  several customer tenants needs a list and an active-customer choice.
