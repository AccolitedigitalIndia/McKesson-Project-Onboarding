# Access matrix (dev)

Generated on 2026-12-22 from the dev database at revision `JOBS_0001` and from the code
(`.claude/skills/sree_reviews/scripts/gen_context.py db`). Role and permission names, counts and the internal tenants only: no user data.
The proposed matrix in code is `mckesson_db.permission_matrix`; migrations decide what each environment holds, so
check the branch's migrations against this table. Read by the `sree_reviews` skill (checks E and F).

Rules that sit outside this table: a role that holds no permission gets no session; a staff member's roles are the
union over their internal tenants; being in the McKesson tenant is visibility only; who sees which case or task is
decided in `services/mckesson-onboard-workflow-runner/src/app/visibility.py` (see CLAUDE.md, staff tasks).

## Roles

| Role | Type | Active | Members | Permissions |
|---|---|---|---|---|
| `bd.sales_ae` | internal | true | 3 | `case.release`, `queue.view_own`, `signoff.business_unit` |
| `credit.specialist` | internal | true | 4 | `queue.view_own`, `signoff.business_unit` |
| `credit.team_lead` | internal | true | 1 | `queue.view_own`, `queue.view_team`, `signoff.business_unit`, `task.reassign` |
| `customer_success.specialist` | internal | true | 4 | `queue.view_own`, `signoff.business_unit` |
| `customer_success.team_lead` | internal | true | 1 | `queue.view_own`, `queue.view_team`, `signoff.business_unit`, `task.reassign` |
| `external.accounts_payable` | external | true | 0 | **none (no session)** |
| `external.licensing_compliance` | external | true | 0 | **none (no session)** |
| `gpo.specialist` | internal | true | 3 | `queue.view_own`, `signoff.business_unit` |
| `gpo.team_lead` | internal | true | 1 | `queue.view_own`, `queue.view_team`, `signoff.business_unit`, `task.reassign` |
| `mdm.specialist` | internal | true | 4 | `queue.view_own`, `signoff.business_unit` |
| `mdm.team_lead` | internal | true | 1 | `queue.view_own`, `queue.view_team`, `signoff.business_unit`, `task.reassign` |
| `onboarding.specialist` | internal | true | 10 | `queue.view_own` |
| `onboarding.team_lead` | internal | true | 3 | `case.view_cross_team`, `queue.view_own`, `queue.view_team`, `task.reassign` |
| `portal.admin` | internal | true | 9 | `case.view_cross_team`, `configurator.access`, `envelope.void_approve`, `invitation.resend`, `queue.view_own`, `queue.view_team`, `roles.manage`, `task.reassign`, `validation.override` |
| `primary` | external | true | 0 | `access.send_invitation` |
| `secondary` | external | true | 0 | **none (no session)** |
| `system.wf_runner` | internal | true | 6 | `queue.view_own`, `wf_runner.access` |
| `technology.specialist` | internal | true | 3 | `queue.view_own`, `signoff.business_unit` |
| `technology.team_lead` | internal | true | 1 | `queue.view_own`, `queue.view_team`, `signoff.business_unit`, `task.reassign` |

## Permissions

| Code | Active | Held by | Required by routes |
|---|---|---|---|
| `access.send_invitation` | true | `primary` | `bff-customer GET /brokers/dea/{license_number}`<br>`bff-customer GET /brokers/accreditation/{npi}`<br>`bff-customer GET /brokers/credit/{tax_id}`<br>`bff-customer GET /customer/{customer_id}`<br>`bff-customer POST /documents/upload`<br>+8 more |
| `case.cancel` | true | **no role** | no route found (may be checked in code or the UI) |
| `case.hold` | true | **no role** | no route found (may be checked in code or the UI) |
| `case.release` | true | `bd.sales_ae` | no route found (may be checked in code or the UI) |
| `case.view_cross_team` | true | `onboarding.team_lead`, `portal.admin` | `bff-customer GET /customers` |
| `configurator.access` | true | `portal.admin` | no route found (may be checked in code or the UI) |
| `document.review` | true | **no role** | no route found (may be checked in code or the UI) |
| `document.upload` | true | **no role** | no route found (may be checked in code or the UI) |
| `envelope.void_approve` | true | `portal.admin` | no route found (may be checked in code or the UI) |
| `envelope.void_request` | true | **no role** | no route found (may be checked in code or the UI) |
| `invitation.resend` | true | `portal.admin` | no route found (may be checked in code or the UI) |
| `onboarding.review` | true | **no role** | no route found (may be checked in code or the UI) |
| `onboarding.view` | true | **no role** | no route found (may be checked in code or the UI) |
| `queue.view_own` | true | `bd.sales_ae`, `credit.specialist`, `credit.team_lead`, `customer_success.specialist`, `customer_success.team_lead`, `gpo.specialist`, `gpo.team_lead`, `mdm.specialist`, `mdm.team_lead`, `onboarding.specialist`, `onboarding.team_lead`, `portal.admin`, `system.wf_runner`, `technology.specialist`, `technology.team_lead` | `bff-customer GET /customer/{customer_id}`<br>`bff-customer GET /insights/{customer_id}`<br>`bff-customer GET /onboarding/{submission_id}/status`<br>`bff-customer GET /requirements/config`<br>`bff-customer GET /validation/{customer_id}`<br>+8 more |
| `queue.view_team` | true | `credit.team_lead`, `customer_success.team_lead`, `gpo.team_lead`, `mdm.team_lead`, `onboarding.team_lead`, `portal.admin`, `technology.team_lead` | no route found (may be checked in code or the UI) |
| `roles.manage` | true | `portal.admin` | `bff-internal POST /api/admin/password-users/import`<br>`bff-internal GET /workflow/case-views`<br>`bff-internal GET /workflow/case-views/{code}`<br>`bff-internal PUT /workflow/case-views/{code}/draft`<br>`bff-internal POST /workflow/case-views/{code}/publish` |
| `rules.edit` | true | **no role** | no route found (may be checked in code or the UI) |
| `rules.review` | true | **no role** | no route found (may be checked in code or the UI) |
| `signoff.business_unit` | true | `bd.sales_ae`, `credit.specialist`, `credit.team_lead`, `customer_success.specialist`, `customer_success.team_lead`, `gpo.specialist`, `gpo.team_lead`, `mdm.specialist`, `mdm.team_lead`, `technology.specialist`, `technology.team_lead` | no route found (may be checked in code or the UI) |
| `task.reassign` | true | `credit.team_lead`, `customer_success.team_lead`, `gpo.team_lead`, `mdm.team_lead`, `onboarding.team_lead`, `portal.admin`, `technology.team_lead` | `bff-internal POST /workflow/tasks/{task_id}/assign`<br>`workflow-runner POST /tasks/{task_id}/assign` |
| `validation.override` | true | `portal.admin` | no route found (may be checked in code or the UI) |
| `wf_runner.access` | true | `system.wf_runner` | no route found (may be checked in code or the UI) |

## Tenants

| Code | Type | Name | Status | Members |
|---|---|---|---|---|
| `MCKESSON` | internal | McKesson | active | 16 |
| `PS` | internal | Provider Solutions | active | 45 |
| `SES` | internal | SES | active | 0 |
| (customer tenants) | external | - | active | 85 tenants |
