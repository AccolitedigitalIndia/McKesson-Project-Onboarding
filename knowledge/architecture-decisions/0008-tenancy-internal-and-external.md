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
3. **D3: any external user can belong to several customer tenants.** *(Changed by MPL-971, migration
   `MPL971_0001`; it replaces the original rule "only a primary external user", which two triggers
   enforced and the owner agreed to drop.)* Giving an existing contact a further customer tenant (a new
   site) is done by an administrator (D6) or by an invitation for that tenant: when the address
   already has an account (pending or active), the invitation-service gives that user the tenant
   (`POST /users/{uid}/tenants`; a tenant code no tenant has yet creates the customer tenant) and sends
   no email. Asking for a tenant the user already has is a 409 `already_member`. A new address and a
   linked one both get 202 `accepted` with no detail in the body; only the calling service is told,
   in the `X-Address-Had-Account` header, and it must not pass that on.
   `is_primary` stays as the flag of who leads an onboarding. It is **per user, not per tenant**:
   a contact is the lead everywhere or nowhere, so "lead at site A, ordinary contact at site B" is not
   expressed. The database no longer stops a tenant having several primary users, nor a multi-tenant
   user from being demoted. An external user with **no** `user_addon_info` row holds no permissions
   (`load_permission_codes`), whatever their tenants. A per-tenant flag is an open item (section 3).
4. **D4: the visibility rule.** A member of the super tenant sees every tenant. Another internal user
   sees the cases whose owning tenant is one of theirs. An external user sees the cases of the customer
   tenants they belong to. No tenants means nothing is visible, never "no filter".
   `mckesson_db.access.tenant_scope` is the one function that says so.
5. **D5: viewing is not acting.** Being in the super tenant gives visibility only. What a person may do
   comes from their roles, read on every call (ADR-0007). A staff member's roles are added together over
   every internal tenant they belong to.
6. **D6: an administrator adds or removes a member.** The admin proxy of `bff-internal` (`roles.manage`)
   adds or removes any membership; the invitation-service adds a customer tenant to an existing
   external user it is asked to invite (D3), and cannot remove one. Adding or removing a member of the super tenant is logged by
   `user-service` as `super_tenant_member_added` / `super_tenant_member_removed`, with the actor.
7. **D7: the tenants come from the database.** The staff access responses list the person's tenants
   (`code`, `name`) and `is_super`. No code compares a tenant name to a string.
8. **D8: two uniqueness checks look across tenants (exceptions to D4).** The Workflow Test Console's start form
   must not create a second customer with the name or the Salesforce id of an existing one, whoever owns it.
   The worker's console routes `GET /salesforce-id` and `GET /customer-name` therefore answer only a bare
   `taken` fact over every tenant, ignoring the caller's tenant scope; they return no row, tenant or id.
   `GET /customer-name` takes the **name only**, never the customer code, so it cannot be used to probe codes.
   A person's start event with a name already used by another tenant is refused with 409
   `customer_name_taken` (the tenant of the same case is exempt). Both answers are a fact that a staff caller
   with the console permission could learn by trying to create the customer anyway.
   **The uniqueness is best effort:** there is no unique index on the tenant name (existing dev and QA data
   already holds duplicates, so one cannot be added without cleaning them up), so two simultaneous starts with
   one name can both succeed. A unique index on the normalized external tenant name is an open item (section 3).

## 3. Open items

- **Unique customer name (decision pending).** D8 checks the name before it creates the customer, with no
  database constraint. A unique index on `lower(btrim(name))` for external tenants needs the existing duplicate
  names in dev and QA removed or renamed first; until the owner decides, the check stays best effort.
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
- **`is_primary` is per user.** Confirm with the owner that this is intended for contacts with several
  tenants, or move the flag onto `user_tenant`. Until then a multi-site contact is primary at every site.
- **Linking a contact to a second site is manual.** Only an administrator (`roles.manage`, through the
  `bff-internal` admin proxy) can do it, and that proxy does not check that the administrator belongs to
  the tenant being given. If "a primary contact adds a site" has to happen without an administrator, it
  needs a staff-side flow in `bff-internal` that checks the requester's tenant scope first.
- **`bff-customer`** still resolves one customer per user (the oldest membership). A primary user in
  several customer tenants needs a list and an active-customer choice.
- **case-service has no tenant scoping (MPL-1061, gap).** Every route of `case-service` takes a bare
  `case_uid` or `opportunity_id` and the runner's calls carry no `X-Tenant-Scope`, so the service checks
  only who the caller is (`@trusted_service_for`), not which tenant's records it may touch. The runner's
  own checks (the scoped person's start event, `_check_scope`) are the only tenant guard, and a leaked
  `workflow-runner` key could read or write the identifiers, values and references of every tenant.
  Accepted for now because only the runner reaches the service and it is not exposed outside the cluster.
  To close it: the runner sends `X-Tenant-Uid` and every `/cases/{uid}/*` route answers 404 when it does
  not match `onboarding_case.tenant_uid`, with wrong-tenant tests; a NetworkPolicy limiting who can reach
  the service is a second layer.
- **`external_ref` is unique across tenants (MPL-1061, gap).** `(system, external_id)` is unique over the
  whole table and the caller chooses `system`, so a start event that carries another customer's Salesforce
  id can claim it first and the real owner then gets `409 salesforce_id_in_use`. A per-tenant key
  `(tenant_uid, system, external_id)` would stop that but also ends the lookup of a case by an id alone
  (the runner finds a case by `subject.external_ref` without a tenant), so it needs that lookup redesigned
  first. Until then the sender of start events must be trusted to send its own ids.
- **A contact is linked to a second customer only if they belong to no tenant yet (MPL-1061).** One email
  is one external user. `PUT /tenants/{uid}/primary-contact` adds an existing user only when they are
  pending, never signed in, made by the same caller and in no tenant; otherwise `409
  existing_user_not_linkable`. So a person who leads two customers cannot be added by a start event; an
  administrator links them by hand (see the previous item).
