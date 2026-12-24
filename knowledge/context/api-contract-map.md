# API contract and caller map

Generated from the code by `.claude/skills/sree_reviews/scripts/gen_context.py code`, and checked for drift in CI. Do not edit by hand:
regenerate. Read by the `sree_reviews` skill (checks D, E, F). Router prefixes come from `APIRouter(prefix=)` in the
same file; a prefix added by `include_router(..., prefix=)` is not included. `dep:` is a permission or scope taken
through a FastAPI dependency instead of a decorator (the runner). A route with no entry is either declared in the service's `authz_wiring.py`/`main.py` (the two BFFs) or a gap to check.

## Routes and their declared authorization

### bff-customer (58 routes)

| Method | Path | Authz | Audited | Handler |
|---|---|---|---|---|
| POST | `/auth/activation/continue` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/activation_router.py:126` |
| POST | `/auth/activation/mfa` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/activation_router.py:396` |
| POST | `/auth/activation/mfa/resend` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/activation_router.py:465` |
| POST | `/auth/activation/passkey` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/activation_router.py:310` |
| POST | `/auth/activation/passkey/options` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/activation_router.py:289` |
| POST | `/auth/activation/passkey/skip` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/activation_router.py:350` |
| POST | `/auth/activation/password` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/activation_router.py:249` |
| POST | `/auth/activation/request-invitation` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/activation_router.py:509` |
| POST | `/auth/activation/resend-invitation` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/activation_router.py:481` |
| POST | `/auth/activation/start` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/activation_router.py:83` |
| POST | `/auth/recovery/okta/finish` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/signin/okta_js_recovery_router.py:154` |
| POST | `/auth/recovery/okta/start` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/signin/okta_js_recovery_router.py:84` |
| POST | `/auth/recovery/password` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/recovery_router.py:147` |
| POST | `/auth/recovery/resend` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/recovery_router.py:82` |
| POST | `/auth/recovery/start` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/recovery_router.py:52` |
| POST | `/auth/recovery/token` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/recovery_router.py:114` |
| POST | `/auth/route` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/auth.py:98` |
| POST | `/auth/signin/cancel` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:605` |
| POST | `/auth/signin/code` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:482` |
| POST | `/auth/signin/code/resend` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:577` |
| POST | `/auth/signin/identify` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:331` |
| POST | `/auth/signin/method` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:628` |
| POST | `/auth/signin/okta/activation/start` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/signin/okta_js_router.py:182` |
| POST | `/auth/signin/okta/complete` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/signin/okta_js_router.py:217` |
| POST | `/auth/signin/okta/lost-passkey` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/signin/okta_js_router.py:150` |
| POST | `/auth/signin/okta/start` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/signin/okta_js_router.py:105` |
| POST | `/auth/signin/passkey` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:887` |
| POST | `/auth/signin/passkey/lost` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:654` |
| POST | `/auth/signin/passkey/options` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:849` |
| POST | `/auth/signin/passkey/replace` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:745` |
| POST | `/auth/signin/passkey/replace/options` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:714` |
| POST | `/auth/signin/passkey/replace/skip` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:803` |
| POST | `/auth/signin/password` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:404` |
| POST | `/auth/signin/resend-invitation` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:931` |
| GET | `/auth/signin/state` | no decorator: declared in `apps/mckesson-onboard-bff-customer/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-customer/src/app/signin/router.py:314` |
| GET | `/auth/whoami` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/auth.py:72` |
| GET | `/brokers/accreditation/{npi}` | `requires('access.send_invitation')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/brokers.py:305` |
| GET | `/brokers/credit/{tax_id}` | `requires('access.send_invitation')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/brokers.py:426` |
| GET | `/brokers/dea/{license_number}` | `requires('access.send_invitation')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/brokers.py:180` |
| GET | `/customer/{customer_id}` | `requires_any('access.send_invitation', 'queue.view_own')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/customer.py:196` |
| GET | `/customers` | `requires('case.view_cross_team')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/customer.py:181` |
| POST | `/documents/upload` | `requires('access.send_invitation')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/documents.py:262` |
| GET | `/documents/{upload_id}` | `requires('access.send_invitation')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/documents.py:516` |
| GET | `/health` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/health.py:24` |
| GET | `/insights/{customer_id}` | `requires_any('access.send_invitation', 'queue.view_own')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/insights.py:66` |
| POST | `/intake/classify` | `requires('access.send_invitation')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/intake.py:156` |
| GET | `/legal/{slug}` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/legal.py:28` |
| GET | `/me` | `authenticated` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/current_user.py:34` |
| POST | `/onboarding/save` | `requires('access.send_invitation')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/onboarding.py:485` |
| POST | `/onboarding/submit` | `requires('access.send_invitation')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/onboarding.py:800` |
| POST | `/onboarding/{submission_id}/action` | `requires_any(*sorted(set(ACTION_PERMISSION.values())))` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/onboarding.py:978` |
| GET | `/onboarding/{submission_id}/status` | `requires_any('access.send_invitation', 'queue.view_own')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/onboarding.py:915` |
| GET | `/requirements/config` | `requires_any('access.send_invitation', 'queue.view_own')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/requirements.py:76` |
| GET | `/settings/document-upload` | `requires_any('access.send_invitation', 'queue.view_own')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/settings.py:80` |
| GET | `/settings/intake` | `requires_any('access.send_invitation', 'queue.view_own')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/settings.py:46` |
| GET | `/validation/{customer_id}` | `requires_any('access.send_invitation', 'queue.view_own')` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/validation.py:114` |
| GET | `/webhooks/okta/events` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/okta_events.py:67` |
| POST | `/webhooks/okta/events` | `public` |  | `apps/mckesson-onboard-bff-customer/src/app/routes/okta_events.py:93` |

### bff-internal (42 routes)

| Method | Path | Authz | Audited | Handler |
|---|---|---|---|---|
| GET | `/api/access` | `authenticated` |  | `apps/mckesson-onboard-bff-internal/src/app/main.py:155` |
| POST | `/api/admin/password-users/import` | `requires(roles.manage)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/password_users.py:35` |
| GET | `/api/admin/settings` | `requires(admin.roles.manage)` |  | `apps/mckesson-onboard-bff-internal/src/app/main.py:179` |
| GET | `/api/cases/{case_id}` | `requires(queue.view_own)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/cases.py:272` |
| POST | `/api/cases/{case_id}/assign` | `requires(REASSIGN)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/queue.py:290` |
| POST | `/api/cases/{case_id}/release` | `requires(queue.view_own, RELEASE)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/queue.py:316` |
| POST | `/api/cases/{case_id}/release-review/config/{key}` | `requires(queue.view_own, RELEASE)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/cases.py:535` |
| POST | `/api/cases/{case_id}/release-review/issues/{issue_id}` | `requires(queue.view_own, RELEASE)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/cases.py:487` |
| GET | `/api/cases/{case_id}/tasks` | `requires(queue.view_own)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/cases.py:295` |
| POST | `/api/cases/{case_id}/tasks/{task_id}/answer` | `requires_any(*ANSWER_PERMISSIONS)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/cases.py:380` |
| PUT | `/api/me/view` | `requires(queue.view_own)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/queue.py:340` |
| GET | `/api/notifications` | `requires(queue.view_own)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/queue.py:365` |
| POST | `/api/notifications/read` | `requires(queue.view_own)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/queue.py:414` |
| GET | `/api/onboarding-settings` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:158` |
| PATCH | `/api/onboarding-settings` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:192` |
| PUT | `/api/onboarding-settings` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:185` |
| GET | `/api/onboarding-settings/core-data-fields` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:260` |
| PATCH | `/api/onboarding-settings/core-data-fields/{field_key}` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:268` |
| GET | `/api/onboarding-settings/current` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:165` |
| POST | `/api/onboarding-settings/held/{version_no}/reject` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:207` |
| POST | `/api/onboarding-settings/held/{version_no}/release` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:198` |
| GET | `/api/onboarding-settings/history` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:171` |
| GET | `/api/onboarding-settings/rejection-reasons` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:220` |
| POST | `/api/onboarding-settings/rejection-reasons` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:228` |
| PATCH | `/api/onboarding-settings/rejection-reasons/{scope}/{code_key}` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:241` |
| GET | `/api/onboarding-settings/versions/{version_no}` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:177` |
| GET | `/api/onboarding-settings/workflow-versions` | `requires(configurator.access)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/onboarding_settings.py:286` |
| GET | `/api/queue` | `requires(queue.view_own)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/queue.py:195` |
| GET | `/auth/login` | no decorator: declared in `apps/mckesson-onboard-bff-internal/src/app/authz_wiring.py` / `main.py` (check there) |  | `apps/mckesson-onboard-bff-internal/src/app/mock/federation.py:43` |
| GET | `/health` | `public` |  | `apps/mckesson-onboard-bff-internal/src/app/main.py:185` |
| GET | `/me/access` | `authenticated` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/me.py:29` |
| GET | `/workflow/case-views` | `requires(roles.manage)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/workflow.py:317` |
| GET | `/workflow/case-views/{code}` | `requires(roles.manage)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/workflow.py:326` |
| PUT | `/workflow/case-views/{code}/draft` | `requires(roles.manage)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/workflow.py:336` |
| POST | `/workflow/case-views/{code}/publish` | `requires(roles.manage)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/workflow.py:355` |
| POST | `/workflow/cases/{case_id}/actions` | `requires_any(*CASE_ACTION_PERMISSIONS)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/workflow.py:291` |
| GET | `/workflow/cases/{case_id}/view` | `requires_any(*VIEW_PERMISSIONS)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/workflow.py:284` |
| GET | `/workflow/onboardings/{onboarding_id}/milestones` | `requires_any(*VIEW_PERMISSIONS)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/workflow.py:222` |
| POST | `/workflow/outbox/{action_id}/retry` | `requires_any(*RETRY_PERMISSIONS)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/workflow.py:370` |
| GET | `/workflow/tasks` | `requires_any(*VIEW_PERMISSIONS)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/workflow.py:210` |
| POST | `/workflow/tasks/{task_id}/approve` | `requires_any(*ACT_PERMISSIONS)` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/workflow.py:236` |
| POST | `/workflow/tasks/{task_id}/assign` | `requires('task.reassign')` |  | `apps/mckesson-onboard-bff-internal/src/app/routes/workflow.py:260` |

### case-service (28 routes)

| Method | Path | Authz | Audited | Handler |
|---|---|---|---|---|
| POST | `/cases` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:38` |
| GET | `/cases/by-opportunity/{opportunity_id}` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:52` |
| GET | `/cases/{case_uid}` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:59` |
| PUT | `/cases/{case_uid}/accounts` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:95` |
| PUT | `/cases/{case_uid}/external-refs` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:129` |
| PUT | `/cases/{case_uid}/identifiers` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:117` |
| PUT | `/cases/{case_uid}/owner` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:83` |
| PUT | `/cases/{case_uid}/primary-user` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:72` |
| POST | `/cases/{case_uid}/records/validate` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:150` |
| PUT | `/cases/{case_uid}/start-values` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:104` |
| POST | `/cases/{case_uid}/workflow/init` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:136` |
| POST | `/cases/{case_uid}/workflow/start` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-case-service/src/app/routes/cases.py:143` |
| GET | `/health` | `public` |  | `services/mckesson-onboard-case-service/src/app/main.py:96` |
| GET | `/onboarding-settings` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:111` |
| PATCH | `/onboarding-settings` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:171` |
| PUT | `/onboarding-settings` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:142` |
| GET | `/onboarding-settings/core-data-fields` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:248` |
| PATCH | `/onboarding-settings/core-data-fields/{field_key}` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:261` |
| GET | `/onboarding-settings/current` | `trusted_service_for(workflow-runner, bff-internal)` |  | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:104` |
| POST | `/onboarding-settings/held/{version_no}/reject` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:205` |
| POST | `/onboarding-settings/held/{version_no}/release` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:191` |
| GET | `/onboarding-settings/history` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:117` |
| GET | `/onboarding-settings/rejection-reasons` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:213` |
| POST | `/onboarding-settings/rejection-reasons` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:226` |
| PATCH | `/onboarding-settings/rejection-reasons/{scope}/{code_key}` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:236` |
| GET | `/onboarding-settings/versions/{version_no}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:129` |
| GET | `/onboarding-settings/workflow-versions` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-case-service/src/app/routes/onboarding_settings.py:271` |
| GET | `/ready` | `public` |  | `services/mckesson-onboard-case-service/src/app/main.py:81` |

### configurator-service (61 routes)

| Method | Path | Authz | Audited | Handler |
|---|---|---|---|---|
| GET | `/adapter-operations` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:284` |
| GET | `/calendars/{key}` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:326` |
| GET | `/case-view-templates` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:315` |
| GET | `/case-views` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/case_views.py:101` |
| GET | `/case-views/{code}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/case_views.py:107` |
| PUT | `/case-views/{code}/draft` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/case_views.py:150` |
| POST | `/case-views/{code}/publish` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/case_views.py:178` |
| PATCH | `/configurator/actions/{action_id}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:365` |
| PATCH | `/configurator/dependencies/{dependency_id}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:357` |
| PATCH | `/configurator/facts/{fact_id}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:424` |
| DELETE | `/configurator/milestones/{milestone_id}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:509` |
| PATCH | `/configurator/milestones/{milestone_id}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:446` |
| GET | `/configurator/settings/document-types` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/portal_settings.py:226` |
| GET | `/configurator/settings/document-types/{type_key}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/portal_settings.py:235` |
| PUT | `/configurator/settings/document-types/{type_key}/rule` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-configurator-service/src/app/routes/portal_settings.py:254` |
| POST | `/configurator/settings/document-types/{type_key}/rule/{version_no}/publish` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-configurator-service/src/app/routes/portal_settings.py:295` |
| GET | `/configurator/settings/intake/{customer_type}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/portal_settings.py:150` |
| PUT | `/configurator/settings/intake/{customer_type}` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-configurator-service/src/app/routes/portal_settings.py:174` |
| GET | `/configurator/step2-settings` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:629` |
| GET | `/configurator/step2-settings/history` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:663` |
| PUT | `/configurator/step2-settings/link-lifetime` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:712` |
| PUT | `/configurator/step2-settings/sender` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:735` |
| PUT | `/configurator/step2-settings/timers` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:670` |
| PATCH | `/configurator/steps/{step_id}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:351` |
| GET | `/configurator/steps/{step_id}/sla-rules` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:546` |
| DELETE | `/configurator/steps/{step_id}/sla-rules/{name}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:586` |
| PUT | `/configurator/steps/{step_id}/sla-rules/{name}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:557` |
| GET | `/configurator/steps/{step_id}/task-clocks` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:748` |
| DELETE | `/configurator/steps/{step_id}/task-clocks/{name}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:783` |
| PUT | `/configurator/steps/{step_id}/task-clocks/{name}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:759` |
| GET | `/configurator/task-types` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:932` |
| PUT | `/configurator/task-types/{code}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:938` |
| GET | `/configurator/versions/{version_id}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:206` |
| POST | `/configurator/versions/{version_id}/approve` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:829` |
| POST | `/configurator/versions/{version_id}/milestones` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:478` |
| POST | `/configurator/versions/{version_id}/publish` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:882` |
| POST | `/configurator/versions/{version_id}/validate` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:818` |
| GET | `/configurator/workflows` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:200` |
| POST | `/configurator/workflows/{workflow_key}/draft` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/configurator.py:216` |
| GET | `/customer-types` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:183` |
| GET | `/customer-types/{customer_type_uid}/current-workflow-version` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:192` |
| GET | `/data-fields` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:253` |
| GET | `/document-types` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:261` |
| GET | `/event-definitions` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:208` |
| GET | `/event-definitions/{event_type}` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:221` |
| GET | `/health` | `public` |  | `services/mckesson-onboard-configurator-service/src/app/routes/health.py:17` |
| GET | `/notification-audiences` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:343` |
| GET | `/notification-templates` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:335` |
| GET | `/parameters/{param_key}` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:237` |
| GET | `/ready` | `public` |  | `services/mckesson-onboard-configurator-service/src/app/routes/health.py:23` |
| GET | `/reason-codes` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:267` |
| GET | `/restart-rules` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:230` |
| GET | `/sla-milestones` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:275` |
| GET | `/task-types` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:296` |
| GET | `/task-types/resolve` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:303` |
| GET | `/workflow-steps` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:175` |
| GET | `/workflow-versions` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:115` |
| GET | `/workflow-versions/{version_uid}` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:127` |
| GET | `/workflow-versions/{version_uid}/milestones` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:167` |
| GET | `/workflow-versions/{version_uid}/snapshot` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:141` |
| GET | `/workflow-versions/{version_uid}/steps` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-configurator-service/src/app/routes/catalog.py:161` |

### invitation-service (6 routes)

| Method | Path | Authz | Audited | Handler |
|---|---|---|---|---|
| GET | `/health` | `public` |  | `services/mckesson-onboard-invitation-service/src/app/routes/health.py:46` |
| POST | `/invitationService` | `trusted_service` |  | `services/mckesson-onboard-invitation-service/src/app/routes/invitations.py:536` |
| POST | `/invitationService/recovery-state` | `trusted_service` |  | `services/mckesson-onboard-invitation-service/src/app/routes/invitations.py:671` |
| POST | `/invitationService/resend` | `trusted_service` |  | `services/mckesson-onboard-invitation-service/src/app/routes/invitations.py:615` |
| POST | `/invitationService/reset-factors` | `trusted_service` |  | `services/mckesson-onboard-invitation-service/src/app/routes/invitations.py:710` |
| GET | `/livez` | `public` |  | `services/mckesson-onboard-invitation-service/src/app/routes/health.py:58` |

### mcp (1 routes)

| Method | Path | Authz | Audited | Handler |
|---|---|---|---|---|
| GET | `/health` | **none found** |  | `services/mckesson-onboard-mcp/src/onboard_mcp/main.py:54` |

### rules (17 routes)

| Method | Path | Authz | Audited | Handler |
|---|---|---|---|---|
| GET | `/catalog` | `trusted_service_for(*CALLERS)`<br>`dep:needs_any(*VIEW)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/catalog.py:21` |
| GET | `/health` | `public` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/health.py:21` |
| GET | `/rules` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/rules.py:47` |
| POST | `/rules` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/rules.py:41` |
| POST | `/rules/validate` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/validation.py:23` |
| POST | `/rules/validate/completeness` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/validation.py:53` |
| POST | `/rules/validate/conflicts` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/validation.py:43` |
| POST | `/rules/validate/quality` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/validation.py:63` |
| POST | `/rules/validate/syntax` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/validation.py:33` |
| DELETE | `/rules/{rule_id}` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/rules.py:72` |
| GET | `/rules/{rule_id}` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/rules.py:60` |
| PUT | `/rules/{rule_id}` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/rules.py:66` |
| POST | `/rules/{rule_id}/approve` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/rules.py:91` |
| GET | `/rules/{rule_id}/audit` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/rules.py:116` |
| POST | `/rules/{rule_id}/reject` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/rules.py:97` |
| POST | `/rules/{rule_id}/submit` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/rules.py:81` |
| GET | `/rules/{rule_id}/versions` | `trusted_service_for(*CALLERS)` |  | `services/mckesson-onboard-rules/src/onboard_rules/routers/rules.py:110` |

### timer-listener (2 routes)

| Method | Path | Authz | Audited | Handler |
|---|---|---|---|---|
| GET | `/health` | `public` |  | `services/mckesson-onboard-timer-listener/src/app/routes/health.py:33` |
| GET | `/livez` | `public` |  | `services/mckesson-onboard-timer-listener/src/app/routes/health.py:27` |

### user-service (49 routes)

| Method | Path | Authz | Audited | Handler |
|---|---|---|---|---|
| GET | `/health` | `public` |  | `services/mckesson-onboard-user-service/src/app/main.py:91` |
| GET | `/ready` | `public` |  | `services/mckesson-onboard-user-service/src/app/main.py:76` |
| GET | `/role-members` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:106` |
| GET | `/role-members` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:171` |
| GET | `/role-members` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:349` |
| GET | `/role-members` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:439` |
| POST | `/role-members` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:93` |
| POST | `/role-members` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:156` |
| POST | `/role-members` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-user-service/src/app/routes/access.py:301` |
| DELETE | `/role-members/{uid}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:141` |
| DELETE | `/role-members/{uid}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:205` |
| DELETE | `/role-members/{uid}` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-user-service/src/app/routes/access.py:383` |
| GET | `/role-members/{uid}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:121` |
| GET | `/role-members/{uid}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:184` |
| GET | `/role-members/{uid}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:366` |
| PATCH | `/role-members/{uid}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:130` |
| PATCH | `/role-members/{uid}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:193` |
| GET | `/role-members/{uid}/access` | `trusted_service_for(bff-internal, workflow-runner, configurator-service)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:398` |
| GET | `/role-members/{uid}/permissions` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:218` |
| POST | `/role-members/{uid}/permissions` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-user-service/src/app/routes/access.py:256` |
| PUT | `/role-members/{uid}/permissions` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-user-service/src/app/routes/access.py:234` |
| DELETE | `/role-members/{uid}/permissions/{permission_uid}` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-user-service/src/app/routes/access.py:277` |
| GET | `/role-members/{uid}/staff-check` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/access.py:424` |
| GET | `/tenants` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/tenants.py:74` |
| POST | `/tenants` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/tenants.py:47` |
| GET | `/tenants/by-name` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/tenants.py:98` |
| POST | `/tenants/tenant` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/tenants.py:123` |
| PUT | `/tenants/tenants/{tenant_uid}/primary-contact` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/tenants.py:138` |
| GET | `/tenants/tenants/{tenant_uid}/primary-users` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/tenants.py:164` |
| GET | `/tenants/tenants/{tenant_uid}/staff/{user_uid}` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/tenants.py:173` |
| GET | `/tenants/{uid}` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/tenants.py:112` |
| GET | `/users` | `trusted_service_for(invitation-service, bff-internal, workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/users.py:345` |
| POST | `/users` | `trusted_service_for(invitation-service, workflow-runner)` | yes | `services/mckesson-onboard-user-service/src/app/routes/users.py:164` |
| GET | `/users/display-names` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/users.py:233` |
| GET | `/users/inactive` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/users.py:296` |
| GET | `/users/invitation-bounces` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/users.py:204` |
| POST | `/users/invitation-bounces` | `trusted_service_for(bff-customer)` |  | `services/mckesson-onboard-user-service/src/app/routes/users.py:187` |
| POST | `/users/okta-status-events` | `trusted_service_for(bff-customer)` |  | `services/mckesson-onboard-user-service/src/app/routes/users.py:253` |
| POST | `/users/okta-status-events/{okta_event_id}/factors-reset` | `trusted_service_for(bff-customer)` |  | `services/mckesson-onboard-user-service/src/app/routes/users.py:286` |
| DELETE | `/users/{uid}` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-user-service/src/app/routes/users.py:469` |
| GET | `/users/{uid}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-user-service/src/app/routes/users.py:334` |
| PATCH | `/users/{uid}` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-user-service/src/app/routes/users.py:391` |
| POST | `/users/{uid}/enable` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-user-service/src/app/routes/users.py:485` |
| DELETE | `/users/{uid}/invitation-bounce` | `trusted_service_for(invitation-service)` |  | `services/mckesson-onboard-user-service/src/app/routes/users.py:453` |
| POST | `/users/{uid}/invite` | `trusted_service_for(invitation-service)` | yes | `services/mckesson-onboard-user-service/src/app/routes/users.py:434` |
| GET | `/users/{uid}/membership` | `trusted_service_for(workflow-runner)` |  | `services/mckesson-onboard-user-service/src/app/routes/users.py:323` |
| PATCH | `/users/{uid}/okta` | `trusted_service_for(invitation-service)` | yes | `services/mckesson-onboard-user-service/src/app/routes/users.py:411` |
| POST | `/users/{uid}/tenants` | `trusted_service_for(bff-internal, invitation-service, workflow-runner)` | yes | `services/mckesson-onboard-user-service/src/app/routes/users.py:501` |
| DELETE | `/users/{uid}/tenants/{tenant_uid}` | `trusted_service_for(bff-internal)` | yes | `services/mckesson-onboard-user-service/src/app/routes/users.py:563` |

### workflow-runner (29 routes)

| Method | Path | Authz | Audited | Handler |
|---|---|---|---|---|
| GET | `/cases` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:86` |
| GET | `/cases/visible` | `trusted_service_for(bff-internal)`<br>`dep:needs_any(*VIEW)` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/case_queue.py:47` |
| POST | `/cases/{case_id}/actions` | `trusted_service_for(bff-internal)`<br>`dep:needs_any(*CASE_ACTION)` | yes | `services/mckesson-onboard-workflow-runner/src/app/routes/case_actions.py:232` |
| GET | `/cases/{case_id}/view` | `trusted_service_for(bff-internal)`<br>`dep:needs_any(*VIEW)` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/case_views.py:81` |
| GET | `/cases/{onboarding_id}` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:94` |
| POST | `/cases/{onboarding_id}/move-time` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:153` |
| POST | `/cases/{onboarding_id}/restore` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:144` |
| GET | `/cases/{onboarding_id}/rules` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:107` |
| POST | `/cases/{onboarding_id}/rules/simulate` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:118` |
| POST | `/cases/{onboarding_id}/trash` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:134` |
| GET | `/customer-name` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:206` |
| POST | `/documents/upload` | `trusted_service_for(bff-internal)`<br>`dep:required_scope`<br>`dep:needs_any(*ACT)` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/documents.py:75` |
| GET | `/event-types` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:182` |
| POST | `/events` | `trusted_service_for(bff-internal, event-source)` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/events.py:204` |
| GET | `/health` | `public` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/health.py:17` |
| GET | `/inbox` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:250` |
| POST | `/invitation-bounces` | `trusted_service_for(bff-customer)` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/invitation_bounces.py:42` |
| GET | `/onboardings/{onboarding_id}/milestones` | `trusted_service_for(bff-internal)`<br>`dep:needs_any(*VIEW)` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/milestones.py:77` |
| GET | `/outbox` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:237` |
| POST | `/outbox/{action_id}/retry` | `trusted_service_for(bff-internal)`<br>`dep:needs_any(*RETRY)` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/outbox.py:44` |
| GET | `/ready` | `public` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/health.py:23` |
| GET | `/salesforce-id` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:196` |
| GET | `/staff` | `trusted_service_for(bff-internal)`<br>`dep:required_scope` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/staff.py:39` |
| GET | `/start-options` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:189` |
| GET | `/tasks` | `trusted_service_for(bff-internal)`<br>`dep:needs_any(*VIEW)` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/tasks.py:280` |
| POST | `/tasks/{task_id}/approve` | `trusted_service_for(bff-internal)`<br>`dep:needs_any(*ACT)` | yes | `services/mckesson-onboard-workflow-runner/src/app/routes/tasks.py:355` |
| POST | `/tasks/{task_id}/assign` | `trusted_service_for(bff-internal)`<br>`dep:needs_any('task.reassign')` | yes | `services/mckesson-onboard-workflow-runner/src/app/routes/tasks.py:553` |
| GET | `/tenant-code` | `trusted_service_for(bff-internal)` |  | `services/mckesson-onboard-workflow-runner/src/app/console/routes.py:220` |
| POST | `/timer-events` | `trusted_service_for(timer-listener)` |  | `services/mckesson-onboard-workflow-runner/src/app/routes/timer_events.py:45` |

## Who may call which service (`callers.py`, trusted service calls)

- **case-service** admits: (see file)
- **configurator-service** admits: (see file)
- **rules** admits: (see file)
- **user-service** admits: (see file)
- **workflow-runner** admits: (see file)

## Outbound service calls (client modules)

### from bff-internal

- GET `/tasks` -> runner_client
- GET `/cases/visible` -> runner_client
- POST `/tasks/{task_id}/approve` -> runner_client

### from workflow-runner

- POST `/cases` -> case-service
- GET `/cases/by-opportunity/{quote(opportunity_id, safe='')}` -> case-service
- GET `/cases/{case_uid}` -> case-service
- PUT `/cases/{case_uid}/primary-user` -> case-service
- PUT `/cases/{case_uid}/owner` -> case-service
- PUT `/cases/{case_uid}/accounts` -> case-service
- PUT `/cases/{case_uid}/start-values` -> case-service
- PUT `/cases/{case_uid}/identifiers` -> case-service
- PUT `/cases/{case_uid}/external-refs` -> case-service
- POST `/cases/{case_uid}/workflow/init` -> case-service
- POST `/cases/{case_uid}/workflow/start` -> case-service
- POST `/cases/{case_uid}/records/validate` -> case-service
- GET `/onboarding-settings/current` -> case-service
- POST `/tenant` -> user-service
- PUT `/tenants/{tenant_uid}/primary-contact` -> user-service
- GET `/tenants/{tenant_uid}/staff/{user_uid}` -> user-service
- GET `/tenants/{tenant_uid}/primary-users` -> user-service

## UI to API: `API_PATHS` constants and the files that use them

| Constant | Path | Used by |
|---|---|---|
| `health` | `/health` | not used in apps/web-* |
| `customer` | `/customer/:id` | `apps/web-customer/src/services/onboardingApi.ts` |
| `customers` | `/customers` | `apps/web-customer/src/services/onboardingApi.ts` |
| `me` | `/me` | `apps/web-customer/src/services/onboardingApi.ts` |
| `validation` | `/validation/:customerId` | `apps/web-customer/src/services/onboardingApi.ts` |
| `intakeClassify` | `/intake/classify` | not used in apps/web-* |
| `requirementsConfig` | `/requirements/config` | `apps/web-customer/src/services/onboardingApi.ts` |
| `documentsUpload` | `/documents/upload` | `apps/web-customer/src/services/onboardingApi.ts` |
| `documentsStatus` | `/documents/:uploadId` | `apps/web-customer/src/services/onboardingApi.ts` |
| `brokersDea` | `/brokers/dea/:license` | `apps/web-customer/src/services/onboardingApi.ts` |
| `brokersAccreditation` | `/brokers/accreditation/:npi` | `apps/web-customer/src/services/onboardingApi.ts` |
| `brokersCredit` | `/brokers/credit/:taxId` | `apps/web-customer/src/services/onboardingApi.ts` |
| `onboardingSave` | `/onboarding/save` | `apps/web-customer/src/services/onboardingApi.ts` |
| `onboardingSubmit` | `/onboarding/submit` | `apps/web-customer/src/services/onboardingApi.ts` |
| `onboardingStatus` | `/onboarding/:id/status` | `apps/web-customer/src/services/onboardingApi.ts` |
| `onboardingAction` | `/onboarding/:id/action` | `apps/web-customer/src/services/onboardingApi.ts` |
| `insights` | `/insights/:customerId` | `apps/web-customer/src/services/onboardingApi.ts` |
| `whoami` | `/auth/whoami` | not used in apps/web-* |
| `authLogin` | `/auth/login` | `apps/web-customer/src/lib/auth/bff.ts`<br>`apps/web-internal/src/auth.ts` |
| `authCallback` | `/auth/callback` | not used in apps/web-* |
| `authLogout` | `/auth/logout` | `apps/web-customer/src/lib/auth/bff.ts`<br>`apps/web-internal/src/auth.ts` |
| `authMe` | `/auth/me` | `apps/web-customer/src/lib/auth/bff.ts`<br>`apps/web-internal/src/auth.ts` |
| `authSession` | `/auth/session` | `apps/web-customer/src/hooks/session/useSessionTimeout.ts`<br>`apps/web-internal/src/hooks/useSessionTimeout.ts` |
| `authSessionExtend` | `/auth/session/extend` | `apps/web-customer/src/hooks/session/useSessionTimeout.ts`<br>`apps/web-internal/src/hooks/useSessionTimeout.ts` |
| `authPasswordLogin` | `/auth/password/login` | `apps/web-customer/src/services/passwordLoginApi.ts`<br>`apps/web-internal/src/lib/passwordLoginApi.ts` |
| `authPasswordStatus` | `/auth/password/status` | `apps/web-customer/src/services/passwordLoginApi.ts`<br>`apps/web-internal/src/lib/passwordLoginApi.ts` |
| `authChoosePassword` | `/auth/password/set-password` | `apps/web-customer/src/services/passwordLoginApi.ts`<br>`apps/web-internal/src/lib/passwordLoginApi.ts` |
| `adminPasswordUsersImport` | `/api/admin/password-users/import` | `apps/web-internal/src/lib/passwordUsersApi.ts` |
| `adminAccessRoles` | `/api/admin/access/auth-groups` | `apps/web-internal/src/lib/roleAdminApi.ts` |
| `adminAccessAssignments` | `/api/admin/access/user-groups` | `apps/web-internal/src/lib/roleAdminApi.ts` |
| `adminAccessPermissions` | `/api/admin/access/auth-permissions` | `apps/web-internal/src/lib/roleAdminApi.ts` |
| `adminAccessStaff` | `/api/admin/access/users` | `apps/web-internal/src/lib/roleAdminApi.ts` |
| `staffAccess` | `/api/access` | `apps/web-internal/src/lib/access.ts` |
| `staffAdminSettings` | `/api/admin/settings` | `apps/web-internal/src/lib/staffApi.ts` |
| `staffQueue` | `/api/queue` | `apps/web-internal/src/lib/queueApi.ts` |
| `staffView` | `/api/me/view` | `apps/web-internal/src/lib/queueApi.ts` |
| `staffCase` | `/api/cases/:caseId` | `apps/web-internal/src/lib/caseApi.ts` |
| `staffCaseAssign` | `/api/cases/:caseId/assign` | `apps/web-internal/src/lib/queueApi.ts` |
| `staffCaseRelease` | `/api/cases/:caseId/release` | `apps/web-internal/src/lib/caseApi.ts` |
| `staffCaseTasks` | `/api/cases/:caseId/tasks` | `apps/web-internal/src/lib/caseApi.ts` |
| `staffCaseTaskAnswer` | `/api/cases/:caseId/tasks/:taskId/answer` | `apps/web-internal/src/lib/caseApi.ts` |
| `staffCaseReleaseIssue` | `/api/cases/:caseId/release-review/issues/:issueId` | `apps/web-internal/src/lib/caseApi.ts` |
| `staffCaseReleaseConfig` | `/api/cases/:caseId/release-review/config/:key` | `apps/web-internal/src/lib/caseApi.ts` |
| `staffNotifications` | `/api/notifications` | `apps/web-internal/src/lib/queueApi.ts` |
| `staffNotificationsRead` | `/api/notifications/read` | `apps/web-internal/src/lib/queueApi.ts` |
| `staffHandoffReadiness` | `/workflow/onboardings/:id/milestones` | `apps/web-internal/src/lib/staffApi.ts` |
| `staffTaskAssign` | `/workflow/tasks/:id/assign` | not used in apps/web-* |
| `staffCaseView` | `/workflow/cases/:id/view` | not used in apps/web-* |
| `staffCaseActions` | `/workflow/cases/:id/actions` | not used in apps/web-* |
| `staffCaseViews` | `/workflow/case-views` | `apps/web-internal/src/lib/caseViewApi.ts` |
| `staffCaseViewTemplate` | `/workflow/case-views/:code` | `apps/web-internal/src/lib/caseViewApi.ts` |
| `staffCaseViewDraft` | `/workflow/case-views/:code/draft` | `apps/web-internal/src/lib/caseViewApi.ts` |
| `staffCaseViewPublish` | `/workflow/case-views/:code/publish` | `apps/web-internal/src/lib/caseViewApi.ts` |
| `signinState` | `/auth/signin/state` | `apps/web-customer/src/services/signinApi.ts` |
| `signinIdentify` | `/auth/signin/identify` | `apps/web-customer/src/services/signinApi.ts` |
| `signinPassword` | `/auth/signin/password` | `apps/web-customer/src/services/signinApi.ts` |
| `signinCode` | `/auth/signin/code` | `apps/web-customer/src/services/signinApi.ts` |
| `signinResend` | `/auth/signin/code/resend` | `apps/web-customer/src/services/signinApi.ts` |
| `signinCancel` | `/auth/signin/cancel` | `apps/web-customer/src/services/signinApi.ts` |
| `signinMethod` | `/auth/signin/method` | `apps/web-customer/src/services/signinApi.ts` |
| `signinPasskeyOptions` | `/auth/signin/passkey/options` | `apps/web-customer/src/services/signinApi.ts` |
| `signinPasskey` | `/auth/signin/passkey` | `apps/web-customer/src/services/signinApi.ts` |
| `signinPasskeyLost` | `/auth/signin/passkey/lost` | `apps/web-customer/src/services/signinApi.ts` |
| `signinPasskeyReplaceOptions` | `/auth/signin/passkey/replace/options` | `apps/web-customer/src/services/signinApi.ts` |
| `signinPasskeyReplace` | `/auth/signin/passkey/replace` | `apps/web-customer/src/services/signinApi.ts` |
| `signinPasskeyReplaceSkip` | `/auth/signin/passkey/replace/skip` | `apps/web-customer/src/services/signinApi.ts` |
| `signinResendInvitation` | `/auth/signin/resend-invitation` | `apps/web-customer/src/services/signinApi.ts` |
| `signinOktaStart` | `/auth/signin/okta/start` | `apps/web-customer/src/services/signinApi.ts` |
| `signinOktaComplete` | `/auth/signin/okta/complete` | `apps/web-customer/src/services/signinApi.ts` |
| `signinOktaLostPasskey` | `/auth/signin/okta/lost-passkey` | `apps/web-customer/src/services/signinApi.ts` |
| `signinOktaActivationStart` | `/auth/signin/okta/activation/start` | `apps/web-customer/src/services/signinApi.ts` |
| `activationStart` | `/auth/activation/start` | `apps/web-customer/src/services/signinApi.ts` |
| `activationContinue` | `/auth/activation/continue` | `apps/web-customer/src/services/signinApi.ts` |
| `activationPassword` | `/auth/activation/password` | `apps/web-customer/src/services/signinApi.ts` |
| `activationPasskeyOptions` | `/auth/activation/passkey/options` | `apps/web-customer/src/services/signinApi.ts` |
| `activationPasskey` | `/auth/activation/passkey` | `apps/web-customer/src/services/signinApi.ts` |
| `activationPasskeySkip` | `/auth/activation/passkey/skip` | `apps/web-customer/src/services/signinApi.ts` |
| `activationMfa` | `/auth/activation/mfa` | `apps/web-customer/src/services/signinApi.ts` |
| `activationMfaResend` | `/auth/activation/mfa/resend` | `apps/web-customer/src/services/signinApi.ts` |
| `activationRequestInvitation` | `/auth/activation/request-invitation` | `apps/web-customer/src/services/signinApi.ts` |
| `activationResendInvitation` | `/auth/activation/resend-invitation` | `apps/web-customer/src/services/signinApi.ts` |
| `recoveryStart` | `/auth/recovery/start` | `apps/web-customer/src/services/signinApi.ts` |
| `recoveryResend` | `/auth/recovery/resend` | `apps/web-customer/src/services/signinApi.ts` |
| `recoveryToken` | `/auth/recovery/token` | `apps/web-customer/src/services/signinApi.ts` |
| `recoveryPassword` | `/auth/recovery/password` | `apps/web-customer/src/services/signinApi.ts` |
| `recoveryOktaStart` | `/auth/recovery/okta/start` | `apps/web-customer/src/services/signinApi.ts` |
| `recoveryOktaFinish` | `/auth/recovery/okta/finish` | `apps/web-customer/src/services/signinApi.ts` |
| `authRoute` | `/auth/route` | `apps/web-customer/src/services/onboardingApi.ts` |
| `legalDocument` | `/legal/:slug` | `apps/web-customer/src/services/legalApi.ts` |
