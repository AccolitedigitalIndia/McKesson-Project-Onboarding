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
  internal user is refused; one with no role yet gets no session and lands on
  `STAFF_PENDING_URL` (default `<WEB_ORIGIN>/role-pending`).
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

### The Workflow Test Console proxy (`/wfr/**`)

With `WF_RUNNER_UI=true` here and `WORKER_CONSOLE_API=true` on the worker, an administrator (`roles.manage`)
or a person with `wf_runner.access` uses the Workflow Test Console in `web-internal` (`/internal/admin/console`);
its calls go through `/wfr/**` on this service (no token to paste; your tenants are added here). A
dev and demo tool: off by default, the routes do not exist without the flag. This service serves no page.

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

A person with a row and no role sees the "role being set up" screen; one with no row is refused
(403) and never created. The tests need no Okta: they create sessions directly (in memory, or in the
database through a fake Okta), see `testing/support.py` and `testing/db_fixtures.py`.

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
