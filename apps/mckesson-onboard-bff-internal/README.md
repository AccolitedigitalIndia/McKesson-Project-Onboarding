# bff-internal

The staff (internal) BFF: the sign-in for McKesson staff and the routes the staff app calls.

## Sessions and authorization (MPL-351)

- **Sessions** live in the database (`onboard.user_session`) through `session-core`, selected by
  `SESSION_BACKEND=db` (the default). `SESSION_BACKEND=memory` keeps auth-core's in-process login
  (local development only), and is refused unless `ENVIRONMENT` is `local`
  (`dev` is a deployed environment and uses the database). db mode needs `DATABASE_URL`, `SESSION_REFRESH_TOKEN_KEYS`,
  `SERVICE_TOKEN_PRIVATE_KEY_PEM`, `SERVICE_TOKEN_KID` and `OIDC_ISSUER` / `OIDC_JWKS_URL` /
  `OIDC_AUDIENCE` (the access token is verified at sign-in); the BFF refuses to start without them.
- **Staff are pre-provisioned.** An administrator creates the person (an internal `onboard.user`
  row) and gives them a role; this BFF never creates one. A sign-in that matches no single existing
  internal user is refused; one with no role yet gets no session and is refused like any other
  failure: they land on the failure page with a reference (`MCK-AUTH-R01-nnnnn`, the `R01` tag
  marks a no-role refusal in the log). `STAFF_PENDING_URL` is no longer used for this.
- **Every route declares what it needs** (`@public`, `@authenticated`, `@requires(...)` from
  `authz_core`); one shared interceptor reads the person's permissions from the database on every
  call, so a role an administrator removes stops working at once. The service does not start with
  a route that declares nothing. Okta groups decide nothing (`STAFF_ACCESS_GROUPS` and
  `STAFF_ROLE_GROUPS` no longer exist).

## Workflow runner (`/workflow`)

A gated pass-through to `services/mckesson-onboard-workflow-runner`: `GET /workflow/tasks`, `POST /workflow/tasks/{id}/approve`,
`POST /workflow/outbox/{id}/retry` and `/workflow/configurator/**` (`configurator.access`). Set
`WORKFLOW_RUNNER_URL` and `WORKFLOW_RUNNER_TOKEN` (the worker's own token); unset means 503. The
configurator calls (`/workflow/configurator/**` and the console's `/wfr/configurator/**`) go to
`services/mckesson-onboard-configurator-service` instead, which owns the `config` schema: set
`CONFIGURATOR_SERVICE_URL` and `CONFIGURATOR_SERVICE_TOKEN` (this service's key, the
`bff-internal` entry of its `CONFIGURATOR_SERVICE_TOKENS`); unset means 503. That service asks
the user-service for `configurator.access` again on every call (`X-Actor-Uid` names the person).
The
person's tenants are read from the database on every call and sent as `X-Tenant-Scope` (a header
from the browser is never forwarded); `actor` on an approval is the signed-in person. The worker's
mock document upload and event door are not exposed (the console is reached through `/wfr`). Permission pairings are proposed,
pending product confirmation.

## Onboarding settings (`/api/onboarding-settings`)

A gated pass-through to the onboarding settings API of `services/mckesson-onboard-case-service` (MPL-1081 /
MPL-1082): read, replace (`PUT`) and change (`PATCH`) the settings document, its history, release or reject a
held version, the rejection reasons, the core data fields, and the read-only workflow versions. Every route
needs `configurator.access` (read from the database on every call); there is no catch-all, each route has
its own method and path, and only `base_version_no`, `limit`, `offset` and `include` are forwarded as query
parameters. Set `CASE_SERVICE_URL` and `CASE_SERVICE_TOKEN` (this service's own key: the `bff-internal` entry
of the case service's `CASE_SERVICE_TOKENS`); unset means 503 on these routes only. The signed-in person's
uid goes on as `X-Actor-Uid` (the case service checks the permission again and records them as the author);
browser headers are never forwarded, and the case service's status and body pass through (a save after the
freeze date is a 202 `held`).

### The Workflow Test Console proxy (`/wfr/**`)

With `WF_RUNNER_UI=true` here and `WORKER_CONSOLE_API=true` on the worker, an administrator (`roles.manage`)
or a person with `wf_runner.access` uses the Workflow Test Console in `web-internal` (`/internal/admin/console`);
its calls go through `/wfr/**` on this service (no token to paste; your tenants are added here). A
dev and demo tool: off by default, the routes do not exist without the flag. This service serves no page.

## Published documents (`/public-docs`)

With `PUBLIC_DOCS=true` this service serves the `docs/public` folder of the repository at `/public-docs/`, with
**no sign-in**, so the team and the customer's architects can browse the design documents in a browser. Folders
are listed, Markdown is shown as a page, and HTML, images, PDF, text, CSV and JSON open as they are (HTML opens in a
new tab from the listing); any other file type, a hidden file, a path that leaves the folder and a symlink out of it are
a 404. Pages carry a restrictive Content-Security-Policy (no outbound calls).

- **Dev, QA and local only**: the boot refuses `PUBLIC_DOCS=true` anywhere else (`env_guard`), and stops when the folder is missing.
  Set in `values-staff-dev.yaml` / `values-staff-qa.yaml`; the staff ingress sends `/public-docs` here only with
  `internalIngress.publicDocs: true`.
- **Downloads**: `?download=1` sends a file as an attachment and a folder as a zip (the listing shows the links; the root is `docs.zip`). The zip has the same filter as the listing (no hidden names, no symlinks, only the served types) and a folder over 200 MB is a 413. On wherever `PUBLIC_DOCS` is on.
- `PUBLIC_DOCS_DIR` moves the folder (default `docs/public`: `/app/docs/public` in the image, which `COPY`s it).
- Everything in `docs/public` is public to anyone who can reach the staff host: put nothing confidential in it.
- A change under `docs/` alone does not start the dev pipeline (`paths-ignore`): it reaches dev with the next build.

## Local development

Staff sign in through Okta (the server-side flow in `auth-core`); there is no local stand-in for it.
Set the `OKTA_*` values in your untracked `.env` (see `.env.local`). Signing in does not create
anyone: the interceptor matches the email to an **existing** internal user and reads their roles
from the database, so the person needs a row first. There is no tracked seed script that creates
users; add the row yourself, for example:

```sql
-- an internal user (staff belong to the reserved internal tenant) ...
INSERT INTO onboard."user" (user_type, email, display_name)
VALUES ('internal', 'admin@mckesson.example', 'Alex Admin');
INSERT INTO onboard.user_tenant (user_uid, tenant_uid)
SELECT uid, '00000000-0000-0000-0000-000000010000' FROM onboard."user"
 WHERE email = 'admin@mckesson.example';
-- ... and a role (one of the matrix roles migration 0011 seeds, e.g. portal.admin)
INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid)
SELECT u.uid, g.uid, '00000000-0000-0000-0000-000000010000'
  FROM onboard."user" u, onboard.auth_group g
 WHERE u.email = 'admin@mckesson.example' AND g.group_name = 'portal.admin';
```

A person with a row and no role gets no session and the plain failure page with a reference; one
with no row is refused (403) and never created. The tests need no Okta: they create sessions directly (in memory, or in the
database through a fake Okta), see `testing/support.py` and `testing/db_fixtures.py`.

### Command Center case data

The My Queue dashboards read cases through one seam, `CaseSource`; today it is either the
mock (`CASE_SOURCE=mock`, local and dev only) or the database (`CASE_SOURCE=db`, which needs
`DATABASE_URL`, checked at start-up). What is real, what is mock and how to plug in the real
case system: [`src/app/cases/README.md`](src/app/cases/README.md). After sign-in everyone lands on
one address, `/internal/dashboard`, which shows the dashboard of the role the person works in:
the one they chose and still hold, else their first role in priority order (`current_role` of
`GET /api/access`). The role switcher saves the choice with `PUT /api/me/view`; the server keeps
it with the session (`onboard.user_session.view_role`) and no role is sent in an address or a
request. The older `/internal/dashboard/<role>` addresses only redirect.

### Running locally: profiles `local` and `local_mock`

`python .claude/skills/start-wfc/start_wfc.py [--profile local|local_mock] [--stop]` starts every service the
Workflow Test Console needs (see the root README). Profile `local` (the default) is the same as dev and QA: the
email + password sign-in at `/login/ba` (`PASSWORD_LOGIN=true`, `SESSION_BACKEND=db`) and the cases from the
database (`CASE_SOURCE=db`; `SIGNIN_GATEWAY` is set empty, so a `mock` left in `.env` does not win); run the `reset-local-db` skill first (both profiles need it). Profile `local_mock` uses the mock sign-in
below (`SIGNIN_GATEWAY=mock`, `SESSION_BACKEND=memory`, `CASE_SOURCE=mock`). Both set `ENVIRONMENT=local`.

### Signing in as each role locally (mock sign-in, profile `local_mock`)

With `SIGNIN_GATEWAY=mock` and `ENVIRONMENT=local` the real app signs in mock staff held in memory
(`src/app/mock/users.py`): no Okta and no staff rows, and each person holds the permissions the
matrix gives their roles. Sign in with `http://localhost:5174/auth/login?login_hint=<email>`
(all at `mckesson.example`):

The app still loads its sign-in settings, so it also needs `SESSION_BACKEND=memory` (no database)
and a value for `OKTA_ISSUER`, `OKTA_CLIENT_ID`, `OKTA_CLIENT_SECRET` and `OKTA_REDIRECT_URI`. Any
placeholder does for the client id and secret: the mock sign-in never calls Okta.

| Email (`@mckesson.example`) | Role                             | Lands on                                   |
| --------------------------- | -------------------------------- | ------------------------------------------ |
| `specialist`                | Onboarding Specialist            | `/internal/dashboard` (its own dashboard)  |
| `onboarding.lead`           | Onboarding Team Lead             | `/internal/dashboard` (its own dashboard)  |
| `account.manager`           | Sales / Account Manager          | `/internal/dashboard` (its own dashboard)  |
| `underwriting`              | Credit / Underwriting Specialist | `/internal/dashboard` (its own dashboard)  |
| `gpo.specialist`            | GPO Specialist                   | `/internal/dashboard` (its own dashboard)  |
| `mdm.specialist`            | MDM Specialist                   | `/internal/dashboard` (its own dashboard)  |
| `lead.and.specialist`       | Team Lead and Specialist         | `/internal/dashboard`, Team Lead first, with the role switch |
| `admin`                     | Portal administrator             | `/internal/admin`                          |
| `pending.role`              | no role                          | refused at sign-in (failure screen, `R01`) |

## Tests

```bash
cd apps/mckesson-onboard-bff-internal
poetry run pytest tests -q            # unit tests: no database
TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5441/migrations_test poetry run pytest itests -q
```

Unit tests are in `tests/`, integration tests in `itests/`, shared helpers in `testing/` (see
`docs/testing-standard.md`).

`TEST_DATABASE_URL` names a **throwaway** database (the tests wipe and rebuild it). The tests that
use it are marked `integration` (`pytest -m integration` runs only those, `-m "not integration"`
skips them); without the variable they are skipped, and `REQUIRE_INTEGRATION=1` makes a missing
variable fail the run instead (for a CI that must not skip them). The database is shared with the
other packages' integration suites: run one suite at a time.
