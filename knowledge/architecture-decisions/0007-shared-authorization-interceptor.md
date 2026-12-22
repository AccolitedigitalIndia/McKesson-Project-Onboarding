# ADR-0007: Shared authorization interceptor, deny by default

- **Status:** Accepted. Built for `bff-customer`, `bff-internal`, `user-service` and `invitation-service`.
  Open items in section 5 must be closed before this ships to a deployed environment.
- **Jira:** MPL-351 (E5-06 server-side authorization, deny by default); builds on MPL-170 (I7 access
  control on every route) and ADR-0006
- **Date:** 2026-11-30
- **Deciders:** Solution Architect, backend team
- **Scope:** who may call which route in every backend (`bff-customer`, `bff-internal`, `user-service`,
  `invitation-service`). **Out of scope:** the permission matrix itself (still "proposed, not signed off",
  migration 0011), the Okta login redirect and cookie/CSRF handling (`auth-core`), and the staff web app.

## 1. Context

- Before this change each backend had its own guard (PR 13 left four separate ones). They declared
  routes differently and one was silent when it did not apply.
- In `bff-customer` the permission codes were checked only with `SESSION_BACKEND=db`. With the
  default (`memory`) only the declaration and the sign-in were enforced, and the log carried a
  `permissions_not_enforced` warning. A deployed environment that kept the default had no permission
  check at all.
- `bff-internal` kept its own in-process sessions and created a staff row at first sign-in, so a person
  Okta knew became a user without anyone granting access.
- A route added and forgotten had no rule in some services.

## 2. Decision

1. **D1: one interceptor in a standalone library, `packages/python/mckesson-onboard-authz-core`.** Routes declare
   `@public`, `@authenticated`, `@requires(...)`, `@requires_any(...)` or `@trusted_service`. One
   `Interceptor` enforces them. `assert_routes_declared` refuses to start an app with a route that
   declares nothing; a route that slips through at run time is a 403 (logged as `access_denied` with the reason
   `route_undeclared`). Every 403 writes exactly one `access_denied` line with a `reason`; a 401 writes
   one `auth_refused` line (no usable identity: no or invalid credentials, an unknown or expired session);
   a 503 writes one error line naming the failed read (`permission_lookup_failed`,
   `session_lookup_failed`, `user_lookup_failed`) with a `reason`. A 401 or 503 is never logged as
   `access_denied`, so a count of `access_denied` means "known callers refused", not outages or probes.
   The older `trusted_service_unconfigured` and `trusted_check_async` events are now the `reason` of an
   `access_denied` line (at error level, since they are misconfigurations); alerts should key on that
   reason. A `Declaration` that is empty or of an unknown kind cannot be built (and is refused if one is
   forged).
   The library does not depend on `session-core`; each backend supplies a caller resolver and a
   permission source.
2. **D2: permissions come from the database on every call, never from a token.** One query,
   `mckesson_db.access.load_permission_codes`, behind `DbPermissionSource`. A role removed in the portal
   stops working on the next request. A store error or a timeout is a 503, never an allow.
3. **D3: the interceptor is mandatory in every service and every environment.** There is no switch.
   `SESSION_BACKEND=db` is no longer what turns enforcement on and `permissions_not_enforced` is gone.
   A service caller (a trusted-service credential) is refused on user routes and a user is refused on
   `@trusted_service` routes.
4. **D4: `bff-internal` moves onto `session-core` sessions** (`onboard.user_session`) and the shared
   interceptor, like `bff-customer`.
5. **D5: staff are added to the database before their first sign-in.** `bff-internal` never creates a
   staff row at sign-in. A sign-in that matches no single row, or a member with no role, gets no
   session; a staff member with no role is refused like any other failure (the failure screen with a
   support reference, `MCK-AUTH-R01-nnnnn`). `STAFF_PENDING_URL` is no longer used for it.
6. **D6: the sign-in backend both BFFs share lives in `packages/python/mckesson-onboard-session-login`**
   (`SessionCoreBackend`, `only_user_type`, `identity_rows`, `wiring`, `SessionCookieResolver`), so
   `session-core` stays free of `auth-core`. `ServiceGuard` in `session-core` is removed; the services
   use `authz-core` with `ServiceTokenResolver`.
7. **D7: the reviewer action's permission is a four-line mapping in code**, `ACTION_PERMISSION`
   (action type to an existing permission code). `POST /onboarding/{id}/action` needs the permission of
   the submitted action type. No new table and no new permission code. The pairings are a proposal.

Also decided with this change: the customer API refuses to boot in production without `DATABASE_URL`
(customer isolation needs the database); `user-service` and `invitation-service`
refuse trusted calls when their shared secret or API key is not configured; `tax_id` and `ein` are
redacted in logs.

## 3. Alternatives considered

| Option | Why not |
| --- | --- |
| Put the interceptor in `session-core` | Forces `session-core` to know about FastAPI routing and the BFF resolvers; `invitation-service` has no sessions at all. |
| Permissions in the service token | Stale until the token expires (ADR-0006 already rejected this). |
| Keep per-service guards, align them by convention | That is the state that produced four guards; convention does not fail a start-up. |
| Keep a `SESSION_BACKEND` switch for enforcement | A deployed environment on the default is unprotected. |
| Create staff rows at first sign-in (as before) | Okta knowing a person is not a grant of access. |
| A database table for the action-to-permission mapping | Four values that change rarely; a table needs an admin screen nobody asked for. |

## 4. Consequences

- **New variables per service.** `bff-customer` and `bff-internal`: `DATABASE_URL`,
  `SESSION_REFRESH_TOKEN_KEYS`, `SERVICE_TOKEN_PRIVATE_KEY_PEM`, `SERVICE_TOKEN_KID`; `bff-internal` also
  `OIDC_*`; `user-service` `USER_SERVICE_TOKENS` (one key per calling service: `bff-internal`, `invitation-service`,
  `bff-customer`; each caller keeps its own as `USER_SERVICE_TOKEN`); `invitation-service`
  `INTERNAL_API_KEY`. All of them need `ENVIRONMENT`.
- **A key per calling service, and routes name their callers.** `user-service` used to open every
  trusted route to anyone holding one shared secret, so a copy taken from the invitation service could
  delete a user or grant a role. Now `USER_SERVICE_TOKENS` holds one key per caller, the key says who
  is calling, and each route names the services it admits (`@trusted_service_for`; the interceptor
  answers 403 `service_not_allowed`, one `access_denied` line with the calling service's name (under `attributes.service`: the envelope `service`
  is the service that wrote the line), never the key).
  `bff-customer` reaches only the bounce route, `invitation-service` the four routes it calls,
  `bff-internal` the role, permission and access routes and the user routes nobody else needs (the
  destructive ones). A bare `@trusted_service` still means "any trusted service" (the invitation
  service's own routes); a test fails when a `user-service` route names no callers. A key is rotated
  by changing it on both sides. Not covered: a stolen key still opens that service's own routes.
- **`ENVIRONMENT` unset means production.** In production the trusted-service credentials must be set
  and the customer API needs `DATABASE_URL`.
- **`bff-customer` `SESSION_BACKEND` defaults to `db`.** `memory` is allowed only with
  `ENVIRONMENT=local` (`dev` is a deployed environment).
- **Bearer callers match an existing `onboard.user` row by email and Okta id.** A row linked to an
  Okta account matches only a token from that account. Local development needs
  `scripts/link_user.py` (or the seed) for every account; a Bearer call never creates a row.
- **Staff must be provisioned and given a role before they sign in.** No role, no session.
- Every request costs one permission query (two indexed reads with the session lookup), as ADR-0006
  already accepted.
- Acceptance criteria are traced to real test ids in each package's `test_ac_traceability.py`; a
  deleted or renamed test fails that file, and so does one that is skipped for good or checks nothing
  (no `assert`, no `pytest.raises`). The gate reads the source: the suites are what run the tests.

## 5. Open items

These are not solved by this change.

- **(a) Staff web app: done.** `apps/web-internal` serves `/role-pending` without a session or an
  API call (a sign-in with no role no longer lands there: it is a plain refusal with a reference), and a 403 from `/api/access` is the no-access screen in every route guard (`/no-access`
  itself renders instead of redirecting to itself). A 401 still goes to sign-in. The customer app's
  sign-in state read (`useSigninState`) is exempt from the global 403 handler, like the sign-in
  mutations.
- **(b) Infrastructure.** `infra/` must set the new variables before this ships: `SESSION_BACKEND=db`,
  `DATABASE_URL`, `SESSION_REFRESH_TOKEN_KEYS`, `SERVICE_TOKEN_PRIVATE_KEY_PEM`, `SERVICE_TOKEN_KID`,
  `OIDC_*` for `bff-internal`, `USER_SERVICE_TOKENS`, `INTERNAL_API_KEY`, `ENVIRONMENT`.
  Services that need a secret refuse to serve trusted calls without it.
- **(c) No CI for the database tests.** The repository has no CI configuration that provides
  `TEST_DATABASE_URL`, so the database-backed authorization tests (the role matrix and others) run only
  where a developer exports it.
- **(d) `ACTION_PERMISSION` pairings.** Product must confirm which permission each reviewer action
  needs, in particular `approve` and `place_hold`. Only the dict values change.
- **(e) The permission matrix** is still "proposed, not signed off". This change enforces whatever
  migration 0011 seeds.
- **(f) Invited users on the Bearer path are refused.** The `/me` first-sign-in activation code
  has been commented out since the demo, so an invited user cannot activate on that path.
- **(g) `GET /users/inactive`** on the other branch needs `@trusted_service` when it is rebased onto
  this one; without a declaration the service will not start.
- **(h) The identity provider must have verified the email.** A Bearer token's email is matched to an
  existing `onboard.user` row. A token that says `email_verified: false` has its email dropped (no
  row matches); a token without the claim is accepted, which is right for Supabase OTP (it only
  issues a token after the person proved they own the address). A different identity provider is a
  conscious decision to make: check that it sets the claim before swapping. A row already linked to
  an Okta account (`user_addon_info.okta_user_id`) matches only a token from that account (its `uid`
  claim, else none), as the cookie sign-in does; only a row with no Okta id yet matches by email.
- **(i) A staff member who loses every role mid-session** resolves as an external caller until their
  session ends. They are refused on every permission route and can still reach `@authenticated`
  routes. It fails closed, and the session ends on its own timeouts or on sign-out.
- **(j) There is no mock sign-in, no demo mode, and `/docs` works only with `ENVIRONMENT=local`.**
  The mock sign-in is gone: `SIGNIN_GATEWAY=mock`, the staff mock federation, the dev links,
  `POST /auth/mock-token`, `MOCK_AUTH` and the unsigned-token path of `get_auth_context` were all
  removed, so every Bearer token is verified against the IdP's keys (`OIDC_*`) and no route accepts an
  unsigned one. Sign-in goes through Okta. The tests read the claims of their own test tokens
  through a stand-in for the signature check in `tests/conftest.py`, and the sign-in router tests
  use a scripted gateway under `testing`. `dev` is a deployed environment, so it gets no `/docs`. `DEMO_MODE`, the
  `/debug/*` controls and the demo seed were removed altogether: customer isolation has no switch.
- **(k) How to run the `bff-customer` database tests.** They need a freshly rebuilt schema each run:
  one module (`test_customer_repo_postgres.py`) ends with `metadata.drop_all` while `alembic_version`
  stays at head, so the next run on the same database finds the migration done and misses the
  `customers` table. Drop and recreate the schemas (or the database) and run `alembic upgrade head`
  between runs of that suite.
- **(l) The internal services keep their own error shape.** `user-service` and `invitation-service`
  answer a 401 with their own body (`ApiError` and `Invalid or missing API key`), unchanged. They now
  carry `x-request-id` and a 403 has the standard envelope with `error.reference`; a 401 has no envelope.
  `user-service` answers an unhandled error with its own 500 body, as before.
