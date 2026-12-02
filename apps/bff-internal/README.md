# bff-internal

The staff (internal) BFF: the sign-in for McKesson staff and the routes the staff app calls.

## Sessions and authorization (MPL-351)

- **Sessions** live in the database (`onboard.user_session`) through `session-core`, selected by
  `SESSION_BACKEND=db` (the default). `SESSION_BACKEND=memory` keeps auth-core's in-process login
  for local development with the mock federation, and is refused unless `ENVIRONMENT` is `local`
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

## Local development with the mock sign-in

`SIGNIN_GATEWAY=mock` (with `SESSION_BACKEND=memory` and `ENVIRONMENT=local`) signs in the test
staff of `src/app/mock_staff.json` (and your own in the git-ignored `src/app/mock_staff.local.json`)
without Okta. The mock only says who signed in: the interceptor still matches the email to an
**existing** internal user and reads their roles from the database, so a mock staff member needs a
row first. There is no tracked seed script that creates users; add the row yourself, for example:

```sql
-- an internal user (staff belong to the reserved internal tenant) ...
INSERT INTO onboard."user" (user_type, email, display_name)
VALUES ('internal', 'admin@mckesson.example', 'Alex Admin');
INSERT INTO onboard.user_tenant (user_uid, tenant_uid)
SELECT uid, '00000000-0000-0000-0000-000000000001' FROM onboard."user"
 WHERE email = 'admin@mckesson.example';
-- ... and a role (one of the matrix roles migration 0011 seeds, e.g. portal.admin)
INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid)
SELECT u.uid, g.uid, '00000000-0000-0000-0000-000000000001'
  FROM onboard."user" u, onboard.auth_group g
 WHERE u.email = 'admin@mckesson.example' AND g.group_name = 'portal.admin';
```

A person with a row and no role sees the "role being set up" screen; one with no row is refused
(403) and never created.

## Tests

```bash
cd apps/bff-internal
TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5441/migrations_test poetry run pytest -q
```

`TEST_DATABASE_URL` names a **throwaway** database (the tests wipe and rebuild it). The tests that
use it are marked `integration` (`pytest -m integration` runs only those, `-m "not integration"`
skips them); without the variable they are skipped, and `REQUIRE_INTEGRATION=1` makes a missing
variable fail the run instead (for a CI that must not skip them). The database is shared with the
other packages' integration suites: run one suite at a time.
