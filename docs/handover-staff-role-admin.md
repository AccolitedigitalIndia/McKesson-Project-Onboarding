# Handover: staff role administration (Admin page)

Parked on 2026-12-14 so another agent can pick it up. Branch: `wf-engine/impl`. The role page itself is committed and pushed; the later
changes (Runner role, review fixes) are listed under "Changes since" below and were committed after this file was
written. The author is returning to the event-driven design document
(`docs/public/3.Workflow Engine/Z_Workflow_Engine_Full_Design_(Reference).html`).

## What was asked

1. A section on the Admin page (`/internal/admin` in web-internal), administrators only, to manage the
   roles of staff. The APIs were assumed to exist; feasibility was checked first.
2. Then: a paginated grid of staff listing their roles.

## What is done

| Area | Change |
| --- | --- |
| bff-internal | The admin proxy moved from `/admin/*` to `/api/admin/access/*` (`src/app/routes/admin.py`). `/api` is the only prefix the staff ingress and the Vite dev proxy carry. A sub-prefix is used because `/api/admin/settings` is registered after the proxy and a catch-all at `/api/admin` would hide it. |
| bff-internal | New `GET /api/admin/access/users` (staff list): `GET` only, `user_type=internal` is always added by the proxy, asking for another `user_type` is a 422. `status` is an allowed query parameter. |
| bff-internal | Bug fixed: a repeated query parameter (`user_uid=a&user_uid=b`) was collapsed to the last value. The proxy now forwards `request.query_params.multi_items()`. Test: `test_a_repeated_query_parameter_reaches_the_service_whole`. |
| user-service | `GET /users` is now open to `bff-internal` as well as `invitation-service` (`routes/users.py`). `GET /user-groups` accepts a repeated `user_uid` (up to 100) so one call returns the roles of a whole page (`access_repository.py`, `access_service.py`, `routes/access.py`). Backward compatible. |
| api-types | `schemas/roleAdmin.ts` (roles, staff, assignments, error body), three `API_PATHS` (`adminAccessRoles`, `adminAccessAssignments`, `adminAccessStaff`), a schema test. |
| web-internal | `lib/roleAdminApi.ts` (TanStack Query hooks), `components/app/StaffRoleGrid.tsx` ("Staff and their roles": paginated grid, 10/25/50 rows, previous/next, one call for the roles of the whole page, a type-ahead search box that filters on the server with `q`, and a "Manage roles" button per row), `components/app/ManageRolesDialog.tsx` (the popup that button opens: the person's roles, add, remove). The earlier "Staff roles" picker section (`RoleManagement.tsx`) was removed, copy in `content/staffCopy.ts` (`ROLE_ADMIN`, `ROLE_GRID`), wiring in `router.tsx`. |
| infra | Comments in `internal-ingress.yaml` and `values-staff-dev.yaml` updated: the admin proxy is now carried by `/api`. No routing change was needed. |

## Tests

- web-internal: `manageRoles.test.tsx` (19, the popup, including the remove confirmation and where the keyboard focus goes), `staffRoleGrid.test.tsx` (13, grid, search on a fake clock, stale-roles guard, popup opening), `manageRolesDialog.test.tsx` (2, the popup while the roles load or fail); the whole package passes.
- api-types: `roleAdmin.test.ts`.
- bff-internal integration (`itests/test_staff_roles.py`, `test_authz_matrix.py`): paths moved to `/api/admin/access/...`, new staff-list and repeated-parameter tests. Needs a throwaway `TEST_DATABASE_URL` (about 3 minutes).
- user-service: `tests/test_service_callers.py` (bff-internal may list users, not create), `itests/test_roles_and_permissions.py` (several `user_uid` at once).
- Verified end to end against real services on a throwaway database through the API (sign in, list staff, list roles, add, duplicate add = 409, remove, page 1 and page 2 with correct roles per person). **The pages were never opened in a real browser by the author.**

## Before it works on dev

- `dev-user-service-tokens` (Key Vault) must contain a `bff-internal` entry, or every call from the page fails with 401/503.
- A staff member must belong to the Provider Solutions tenant. Roles are given in that tenant (the service default). Otherwise the add returns 422 `not_a_member` and the page says so.
- Internal roles hold no permissions in the database except `portal.admin` (dev/QA, via `PWLOGIN_0002`). Giving a role gives no access until a role-to-permission mapping is applied. The page says so.

## Known gaps and ideas (none decided)

- The grid lists every internal user, including the disabled system user `workflow-engine@system.invalid`. It probably should not be listed or manageable.
- Nothing stops an administrator removing their own `portal.admin` role.
- The page shows role names, not the tenant a role is held in.
- No status filter on the grid. The search (name or email, `q`) is done by the server, case-insensitive.
- Tenant choice when giving a role is not offered (default tenant only).

## Running it locally (what the author did)

Staff sign-in is Okta-only when `ENVIRONMENT=local`, and the email + password sign-in is dev/QA only. To see the pages locally:

1. A throwaway Postgres database, migrated to head with `ENVIRONMENT=dev` (`python -m alembic -c alembic.ini upgrade head` in `packages/python/mckesson-onboard-db`). `PWLOGIN_0002` gives `portal.admin` its permissions but creates no person: the first administrator comes from step 2 (a CSV row for a staff member with the `portal.admin` role, loaded with `python -m session_login.import_cli`).
2. Test people from a CSV (columns as in `apps/web-internal/public/templates/user-import-template.csv`; staff rows need a role) with `python -m session_login.import_cli users.csv` (run inside the bff-internal Poetry environment with the package `src` folders on `PYTHONPATH`, as in that package's `pyproject.toml` `pythonpath`). Delete the CSV afterwards: it holds the answers in clear text.
3. user-service on 8003 (`USER_SERVICE_TOKENS='{"bff-internal":"<throwaway, 32+ chars>"}'`), bff-internal on 8001 with `ENVIRONMENT=dev`, `PASSWORD_LOGIN=true`, a Fernet key in `SESSION_REFRESH_TOKEN_KEYS`, an EC P-256 PEM in `SERVICE_TOKEN_PRIVATE_KEY_PEM` (RSA is refused), `SERVICE_TOKEN_KID`, `WEB_ORIGIN=http://localhost:5174`, `USER_SERVICE_URL`/`USER_SERVICE_TOKEN`, and https placeholder URLs for the `OKTA_*`, `OIDC_*` and `LOGIN_FAILURE_URL` settings (outside local they must be https; password sign-in does not use them).
4. web-internal: `npx vite --port 5174` in `apps/web-internal`. Sign in at `/login/ba` (first time: date of birth and two answers from the CSV, then choose a password), then open `/internal/admin`.

State left on the author's machine (all local, throwaway; stop or drop when no longer needed): user-service on 8003, bff-internal on 8001, Vite on 5174, and the database `roles_local` in the Docker container `wfr-test-db` (port 5463), plus the test databases `bff_internal_test` and `us_test` in the same container. Nothing there is shared with anyone. The user's own databases were not touched.

## Not part of this work

- Nothing was deployed. No Azure or Terraform change was made (the ingress needed none).
- The earlier uncommitted-design-document thread is separate: see `docs/public/3.Workflow Engine/Z_Workflow_Engine_Full_Design_(Reference).html`.

## Changes since this note was written

- **Roles still loading in the grid:** the assignments query no longer keeps the previous page's data, so a new page, size or search never shows the old people's roles (or "No roles") against the new rows. While the roles of a new page load, the table and its pagination stay (the cells say "Loading…", the table is `aria-busy`), so the keyboard focus is not lost; the table is replaced by "Loading…" only on the first load.
- **Manage roles popup:** Remove now asks first ("Yes, remove" / "Cancel", each labelled with the role and the person, the focus moving to the answer and back); it shows a loading or error state (with retry) while the list of roles is not known; the failure text no longer says nothing was changed.
- **`system.wf_runner` role (dev and QA; also `local`, but only against a local database host):** migration `WFRUNNER_0001` creates the role and the permission `wf_runner.access`. The Workflow Test Console (`/internal/admin/console` in web-internal, through `/wfr` on the staff API, and the worker's events and console routes) admits `roles.manage` or `wf_runner.access`. The permission is the whole Runner, not only its screen (events, clock moves, trash and restore), but it does not reach the workflow definition: the worker's `/configurator` routes need `configurator.access`. The two lists of codes are in `routes/wf_runner.py` (`RUNNER_PERMISSIONS`) and the worker's `permissions.py` (`RUNNER`): keep them equal. The role holds nothing else, so some Runner panels that the worker gates on other permissions can still refuse it.
- **Grid, later fixes:** the range and page labels follow the rows on screen (not the page just asked for); a failed load shows the error above a pagination that stays (Next again retries); a page past the end falls back to the last one; a role held in two tenants shows once; inactive roles are named (the popup marks them "inactive" and never offers them), the roles list and one person's assignments are read to the end across pages.
- **Popup, later fixes:** a role chosen but given meanwhile is not sent; the focus moves to the role list as soon as a removal is confirmed; an error code is looked up with `Object.hasOwn`.
- **Access:** `GET /users` is staff-only for the `bff-internal` caller in user-service itself, and the admin proxy accepts `q` and `status` on the staff list only. `wf_runner.access` opens the console's events and the console routes (clock, trash, restore) but NOT the workflow definition (`/configurator` needs `configurator.access`); a worker test checks both. The migration's downgrade keeps the permission if another role was given it meanwhile. `PWLOGIN_SEED=off` (test suites only) skips the role while Alembic still records the revision.
