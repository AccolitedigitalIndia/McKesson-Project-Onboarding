# Who sees which case and task (staff)

Hand-written from `services/mckesson-onboard-workflow-runner/src/app/visibility.py` (its module docstring is the rule) and
`mckesson_db.access` / `mckesson_db.departments` / `mckesson_db.permission_matrix`. **When `visibility.py` changes, change this file in
the same PR** (the `sree_reviews` skill checks that). Read by the skill for checks E and F. Not generated: if this file and the code
disagree, the code is right and this file is a finding.

## Order of the rules

1. **Tenant scope first** (ADR-0008, `mckesson_db.access.tenant_scope`): a case outside the caller's tenants is never visible. No tenants
   means nothing. A role-level rule below only narrows inside the scope; no permission widens the scope itself.
2. **Then the role rules** below (a person's roles are the union over every internal tenant they belong to; `user_group.tenant_uid`
   does not narrow them).
3. A case or task the caller may not see is a **404**, the same answer as one that does not exist.

## Who sees what, inside their tenant scope

| Caller | Tasks they see | Cases they see |
|---|---|---|
| Holds `case.view_all_in_tenant` (migration `VIS_0001`: `onboarding.team_lead`, `portal.admin`; an administrator may map it to another role), or a member of the McKesson (super) tenant | every task | every case |
| The local Runner (no sign-in, `Actor.dev`) | every task its tenant scope allows | same |
| The **owner** of a case (`owner_user_uid`), whatever their role (an Onboarding Specialist sees only the cases they own) | every task of that case | cases they own |
| A **department team lead** (`<dept>.team_lead`: credit, mdm, gpo, technology, customer_success) | every task of the department, assigned or not | cases that have, or once had, a task for the department |
| A **department specialist** (`<dept>.specialist`) | only tasks assigned to them | cases that have, or once had, a task for the department |
| Any other role (for example `bd.sales_ae`) | unassigned tasks addressed to the role | cases that have such a task |
| A caller with no roles, no tenants and no owned case; a caller that is not a person | nothing | nothing |

A task **assigned to a person** is seen only by that person, the department's team lead, the case owner and the full-view callers.

## Where the rules are applied

Applied through `visibility.py`: the task routes (list, read, approve, assign), the outbox retry, `GET /cases/{id}/view`, the
handoff-readiness route and the document upload (after its tenant scope; a case the caller cannot see is a 404, the same as a
missing one). **Not applied** (they check only the tenant scope and their own permission): the events routes. A role-level rule
there is "not built yet" in the module's own words: a change that adds sensitive data to those routes should be checked against this.

## Who may assign

- A department task goes first to the department's team lead, who assigns it by hand (`POST /tasks/{id}/assign`: only the lead of
  that department, only to a specialist of that department in the case's tenant).
- Who a Team Lead may pick as **case owner** follows the assigner's tenant (`mckesson_db.access.owner_pool_tenants`): a Provider
  Solutions or SES lead picks from that tenant; a McKesson lead picks from the case's tenant or the McKesson tenant.
  `owner_qualifying_tenants` (case tenant or McKesson) is the wider test used when no assigner is known (the owner-release pass,
  the `assign_owner` event).
- A task whose assignee is disabled or loses the role goes back to the lead's queue.

## Questions to ask of a change

- Does a new read path (route, export, count, search, event, notification, cache) go through `visibility.py`, or only the tenant scope?
- Does a new role or permission mapping change who is "full view"? (`VIS_0001`, the Permissions admin page.)
- Does a join or `OR` let a specialist see another person's assigned task, or a lead see another department's?
- Is the absence of a case answered as 404 for both "no such case" and "not yours"?
