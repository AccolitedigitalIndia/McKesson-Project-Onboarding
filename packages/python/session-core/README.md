# session-core

Server-side sessions for users of any type, short-lived service tokens, and Okta token reading.
A library, not a service: the backends import it. Nothing here is wired into a backend yet.

## The flow

1. **Sign in.** `OktaTokenReader` verifies the Okta access token and reads who signed in (`uid`). The user must
   already exist and be `active`: a sign-in never activates an account. A token with no `uid` claim (its id fell back to `sub`, e.g. a client-credentials token) is refused. A staff member (internal user)
   needs at least one permission from the roles an admin assigned in the portal (`user_group`); Okta sends
   staff no groups and nothing is written at sign-in. An external user
   must belong to an active tenant and have a role (`primary` or `secondary`). No permission, no
   session. `SessionService.login` creates a row in `onboard.user_session` and returns a random
   secret for the cookie. Only the SHA-256 of the secret is stored.
2. **Every request.** `SessionService.authenticate(secret)` refuses a session that is unknown, past
   its maximum life, idle for too long, or whose user is no longer `active` (`SessionInvalid`, and
   the row is deleted). Permissions are read from the database on every call, so a role removed in the
   portal stops working at once and nothing needs refreshing: `RoleRefreshRequired`, `refresh_roles`
   and `SESSION_ROLE_REFRESH_SECONDS` are kept for callers written against the earlier design and no
   longer have any effect. "Last seen" is written at most every `SESSION_TOUCH_INTERVAL_SECONDS`.
3. **Calling a service.** `SessionService.service_token(view, audience)` mints an ES256 token for one
   service (60 seconds by default) carrying the user id, the session id and the user's tenants.
4. **In the service.** `ServiceTokenVerifier.verify` checks the token. The service then loads the
   session with a `SessionReader`, applies `session_problem(view, policy, now)` (the one rule for
   "is this session live") and reads the user's permissions on every call.
5. **Sign out.** `logout` ends every session of the user. `end_user_sessions` is the entry point for
   an Okta event-hook handler; the handler must authenticate the hook itself.

Ending a session deletes its row. The reason goes to an `AuditSink` (ids and a short reason code).

## Permissions and tenants

| User type | Permissions | Tenants |
| --------- | ----------- | ------- |
| internal  | the roles assigned in the portal (`user_group`, via `mckesson_db.access.load_staff_access`, internal tenant), read on every call | `user_tenant` (the internal tenant) |
| external  | the matrix groups named `primary` / `secondary`, chosen by `user_addon_info.is_primary` | `user_tenant`: one or more active tenants |

The matrix groups `primary` and `secondary` must exist (with their permissions) for external users to sign in; migration 0010 seeds them with the same permissions (`wizard.access`), because a customer's role does not change access. A sign-in of an external user whose role resolves to nothing is logged as `external_role_empty`.

The tenants are read again for every token, so a membership change applies to the next one; a
suspended tenant is not listed. A token may list at most `SERVICE_TOKEN_MAX_TENANTS` tenants: a user
with more gets `TooManyTenants` on every call, not a truncated list.

## Configuration (environment)

| Variable | Default | Meaning |
| -------- | ------- | ------- |
| `SESSION_IDLE_TIMEOUT_SECONDS` | 300 | a session with no activity for this long ends |
| `SESSION_MAX_LIFETIME_SECONDS` | 28800 | a session ends this long after sign-in, whatever |
| `SESSION_ROLE_REFRESH_SECONDS` | 900 | no longer has any effect (permissions are read on every call); kept so existing configuration still loads |
| `SERVICE_TOKEN_TTL_SECONDS` | 60 (max 300) | life of a service token |
| `SESSION_TOUCH_INTERVAL_SECONDS` | 30 | how often "last seen" is written (shorter than the idle timeout) |
| `SERVICE_TOKEN_MAX_TENANTS` | 50 | most tenants one service token may list |
| `SESSION_REFRESH_TOKEN_KEYS` | unset | Fernet keys (comma separated, first encrypts) for the stored Okta refresh token; without one, no refresh token is stored (it is only needed to revoke it at Okta when the user signs out) |
| `OIDC_JWKS_URL`, `OIDC_ISSUER`, `OIDC_AUDIENCE` | | Okta token verification (`OIDC_AUDIENCE` is required unless `ENVIRONMENT=local`) |
| `OIDC_CLIENT_IDS` | unset | optional: only tokens issued to these Okta clients are accepted |
| `AUTH_GROUPS_CLAIM`, `AUTH_EMAIL_CLAIM` | `groups`, `email` | claim names |

A bad value stops start-up with an error that names the variable. The email claim is optional: a
default Okta access token has none, and access is decided by the user row. Okta puts `sid` in the ID
token, so `idp_session_id` stays empty unless the access token carries it.

## Using it

```python
policy = SessionPolicy.from_env()
service = SessionService(
    store=DbSessionStore(db),
    permissions=DbPermissionStore(db),
    tenants=DbTenantDirectory(db),
    issuer=ServiceTokenIssuer(KeySet.from_pem(private_pem, "k1"), "bff-internal", policy),
    audit=None,  # None logs ids only (LoggingAuditSink)
    policy=policy,
    vault=TokenVault.from_env(),
)
claims = await OktaTokenReader(OktaSettings.from_env()).read_async(access_token)
issued = await service.login(
    claims, UserRef(user.uid, user.user_type, user.status), refresh_token=okta_refresh_token
)

view = await service.authenticate(
    cookie_secret
)  # SessionInvalid: unknown, expired, idle, not active
token = await service.service_token(view, "user-service")  # NoTenant / TooManyTenants possible

# on the receiving side
claims = ServiceTokenVerifier({"k1": public_pem}, "bff-internal", "user-service").verify(token)
```

After Okta rotates the refresh token, store the new one with `rotate_refresh_token`.

## Transactions

The `Db*` classes work on one `AsyncSession` and never commit: the caller owns the transaction.

- `login` raising `NoRole` has already ended the user's other sessions, and `refresh_roles` returning
  `False` has already deleted the session. **Commit before answering**; a rollback would undo them.
  (`refresh_roles` returns a result instead of raising for this reason.)
- `authenticate` deletes an expired or idle session before raising. The rejection does not depend on
  the delete, so a rollback only leaves a row for `purge_expired`.

## Keys and rotation

- **Generate a signing key** (EC P-256): `openssl ecparam -name prime256v1 -genkey -noout | openssl pkcs8 -topk8 -nocrypt`.
  The public part: `openssl pkey -pubout`. **If a signing key leaks**, remove its public key from every
  service at once: tokens signed with it stop verifying, and they would have expired within
  `SERVICE_TOKEN_TTL_SECONDS` anyway.
- **Service-token signing key** (EC P-256, PEM). Only the backend that issues tokens holds the private
  key. To rotate: add the new public key to every verifier (`public_pems` by key id), wait until
  they have all rolled out, switch the issuer to the new key and key id, and drop the old public key
  after `SERVICE_TOKEN_TTL_SECONDS` (at most 5 minutes). Do not put the PEM in a plain environment
  variable of a shared deployment: mount it from the secret store.
- **Refresh-token keys** (`SESSION_REFRESH_TOKEN_KEYS`). Generate one with `Fernet.generate_key()`.
  To rotate, put the new key first and keep the old one for the maximum session lifetime (8 hours by
  default), then drop it.
- Okta rotates the refresh token on every use. After using it, store the new one with
  `rotate_refresh_token`; replaying the old one can make Okta revoke the whole token family.

## For the backend that wires it in

- Cookie: `HttpOnly; Secure; SameSite=Lax`, holding only the secret. (`Strict` is not sent on the
  first navigation that comes back from Okta, so the user would be sent to Okta twice.) A new one is made at every
  sign-in; signing in again does not end earlier sessions (sign out does).
- Protect state-changing routes against CSRF.
- Never log the secret, a token, an email or a group list. Logging uses the shared `onboard_logging`
  package (ADR-0005); the host app puts `packages/python/logging/src` on its path, as the other
  deployables do.
- Schedule the purge: `python -m session_core.purge` (it needs `PYTHONPATH=packages/python/logging/src`,
  because `onboard_logging` is not an installed package) (a user who closes the tab never presents the
  cookie again, so nothing else deletes the row). It deletes sessions past their maximum life or idle
  longer than the idle timeout, in batches, and exits 0 (done), 1 (failed) or 2 (bad configuration).
  Run it every few minutes; two overlapping runs are safe.
- Sign-out ends the sessions here but does not revoke the Okta refresh token: call Okta's revoke
  endpoint with `SessionService.refresh_token(...)` before ending the session if that matters.
- Authenticate any Okta event-hook call before it reaches `end_user_sessions`.

## The route guard (service side)

`session_core.guard` is the deny-by-default check a service runs before every route:

```python
guard = ServiceGuard(
    ServiceTokenVerifier({"k1": public_pem}, "bff-internal", "user-service"),
    db_lookup_provider(session_factory),  # a short read-only session per request
    SessionPolicy.from_env(),
    lookup_timeout=3.0,  # seconds for the session + permission reads
)
app = FastAPI(dependencies=[Depends(guard)], docs_url=None, redoc_url=None, openapi_url=None)


@router.get("/cases")
@requires("case.view")  # all listed codes are needed
async def list_cases(caller: Annotated[Caller, Depends(get_caller)]): ...


@app.get("/health")
@public  # nothing is checked
async def health(): ...


@router.get("/users")
@trusted_service  # a trusted internal service, no user: the service's own check decides
async def list_users(): ...


assert_guarded(app)  # at start-up, after the last route is added
```

A route with neither decorator is refused (403) and logged `route_undeclared`. For the rest: no or bad
token or audience -> 401; the session is unknown, expired, idle, the user is not `active` or is not
the token's user -> 401; an external user whose token lists no tenant, or a missing permission -> 403;
the database failing or slower than `lookup_timeout` -> 503. Permissions are read on every call and
never taken from the token, and the guard never writes.

What the guard does **not** cover, and how to stay safe:

- An app-level dependency only runs for the app's own `APIRoute`s. A mounted app, `StaticFiles`, a
  plain Starlette route, a WebSocket route and FastAPI's `/docs`, `/redoc` and `/openapi.json` are
  **open**. `assert_guarded(app)` refuses all of them at start-up (pass `docs_ok=True` to keep the docs
  public on purpose), and refuses a missing guard, a guard replaced in `dependency_overrides` and a route
  with no declaration (`allow_undeclared=True` to skip that one). Call it once, after the last route.
- `Caller.tenant_uids` comes from the signed token, so it is as old as the token (60 s by default);
  permissions are live. A handler that isolates tenants relies on the tenant list at token age.
- The guard decides once, before the handler. A sign-out or a removed permission during a long handler
  is not seen; re-check inside the handler for a high-risk write.
- It does not enforce the role-refresh interval: only the BFF mints tokens, after `authenticate`.
- Errors are FastAPI `HTTPException`s (`{"detail": ...}`), not the ADR-0005 envelope yet.

## Not in this package

The Okta login and callback routes and cookie and CSRF handling (`auth-core`), the Okta event-hook handler, and
matching an Okta identity to a user row (`bff-customer`: `app/session_backend/user_lookup.py`). The BFF side of
the wiring is `SessionCoreBackend` in `apps/bff-customer/src/app/session_backend/` (`SESSION_BACKEND=db`); the guard
is registered app-wide in `user-service` (every route declares `@public`, `@trusted_service` or `@requires`, and `assert_guarded`
runs at start-up). `@trusted_service` needs the `trusted_service_check` the service passes to `ServiceGuard` (it raises to
refuse): a guard without one refuses such a route, and `assert_guarded` refuses to start. The BFFs do not use `ServiceGuard` (their callers are browsers, not services): `bff-customer` has its own `app/authz.py` and `bff-internal` an `app/route_audit.py`.

## Tests

```bash
poetry run pytest                      # unit tests; the database tests are skipped
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/some_test_db poetry run pytest
```

The database tests wipe `TEST_DATABASE_URL` (its name must contain `test`) and rebuild it with the
migrations of `packages/python/db-migrations`. CI sets `REQUIRE_INTEGRATION=1`, so a missing URL fails
the build instead of skipping them.
