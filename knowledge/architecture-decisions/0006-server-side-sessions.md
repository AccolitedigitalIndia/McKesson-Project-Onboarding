# ADR-0006: Server-side sessions and service tokens

- **Status:** Accepted. The library (`packages/python/mckesson-onboard-session-core`), the `user_session` table and the
  service-side route guard are built. `bff-customer` uses them with `SESSION_BACKEND=db` (default `db`);
  `bff-internal` and the guard on every `user-service` route follow.
- **Jira:** MPL-299 (I26 server-side session), MPL-164 (I5 groups to role), MPL-303 (I11 session
  timeouts), MPL-265 (I24 shared auth module), MPL-170 (I7 access control on every route)
- **Date:** 2026-11-23
- **Deciders:** Solution Architect, backend team
- **Scope:** sessions for **internal and external** users behind the BFFs (`bff-internal`,
  `bff-customer`) and the way the BFFs tell the internal services (`services/`) who is calling.
  **Out of scope:** the Okta login redirect, cookie and CSRF handling, matching an Okta identity to a
  user (these stay with `auth-core` and the BFFs), and the route guard in the services (a later change).

## 1. Context

- The BFFs must not hand tokens to the browser (I26): the browser holds a cookie, the backend holds the
  session.
- `auth-core` keeps sessions in memory, which is lost on restart and not shared between replicas.
- Services sit behind a BFF and must know who is calling, which tenants the user belongs to and what
  the user may do, without trusting the browser.
- The permission matrix (`auth_group`, `auth_permission`, `auth_group_permission`) and, for staff,
  the roles an admin assigns in the portal (`user_group`, migration 0008) already exist. A user can
  belong to several tenants (`user_tenant`).

## 2. Decision

1. **A session is a row in `onboard.user_session`** (PostgreSQL, shared by all instances), for a user of
   any type. The browser holds a random 256-bit secret in an HttpOnly cookie. Only its SHA-256 is stored.
   Ending a session deletes the row. The table holds no groups, no permissions and no tenant.
2. **The Okta access token is read once, at sign-in, and not stored.** The Okta refresh token may be
   stored, **encrypted** (Fernet, key from configuration), so it can be revoked at Okta on sign-out
   (and tokens renewed on the server). It is replaced whenever Okta rotates it.
3. **Sign-in never activates an account.** Only `active` users get a session.
4. **Permissions.** *(Amended after the portal-roles change on `demo`: Okta sends staff no groups, so
   a sign-in no longer writes permissions and there is no role refresh.)* A staff member's
   permissions are the roles an admin assigned in the portal (`user_group`, read through
   `mckesson_db.access.load_staff_access`, over all the internal tenants the user belongs to, ADR-0008) and the permissions those roles
   carry. An external user's permissions come from their role (`primary` or `secondary`,
   `user_addon_info.is_primary`) through the matrix groups of those names. Both are read from the
   database on every call, so a change applies at once. An external user must belong to an active
   tenant. *(Originally: staff permissions were rewritten from their Okta groups at sign-in and at
   every 15-minute role refresh. `SESSION_ROLE_REFRESH_SECONDS`, `RoleRefreshRequired` and
   `refresh_roles` remain for compatibility and have no effect.)*
5. **Service tokens.** For each call to a service the BFF mints an ES256 JWT (60 seconds by default, never
   more than 300) for that one service. It carries only the user id, the session id and the user's
   tenant ids. Permissions are not in the token: the service reads them on every call. Only the BFF
   holds the private key; services hold public keys by key id, so keys rotate without downtime.
6. **One session per user.** A new sign-in ends the user's other sessions, in the same transaction that
   creates the new one, so a user is signed in on one device at a time (the older browser gets 401 on
   its next call). **Sign-out ends every session of the user.** `end_user_sessions` is the single entry
   point for both and for an Okta event-hook handler.
7. **Every lifetime is configuration** (idle 5 minutes, maximum 8 hours, token
   60 seconds, tenants per token 50). A bad value stops start-up.
8. **Fail closed.** Any store, key or token problem refuses the request. A route that declares no
   permission is refused (the service-side guard).
9. **A scheduled job deletes dead sessions** (`python -m session_core.purge`): past their maximum life
   or idle longer than the idle timeout.

## 3. Alternatives considered

| Option | Why not |
| --- | --- |
| A signed session JWT held by the browser | Cannot be ended early, permissions go stale inside it, and tokens must not reach the browser (I26). |
| Redis for sessions | New infrastructure for the same job: the shared database already exists, revocation is instant, and a lookup is two indexed queries. |
| Keep `auth-core`'s in-memory store | Lost on restart and not shared across replicas; it also holds the Okta access token in plaintext. |
| Permissions or tenants inside the service token | Stale until the token expires; a removed permission would keep working. Tenants are listed because the service needs them without a lookup, and they are re-read for every token. |
| One package for login and sessions | Login (`auth-core`) is live in two BFFs; sessions need database dependencies it should not force on every consumer. The two are integrated, not merged. |

## 4. Consequences

- A session lookup adds two indexed queries per request, and the service-side check adds the same.
- A user with more than `SERVICE_TOKEN_MAX_TENANTS` tenants gets no service token; the limit is
  configurable.
- Internal users need the refresh-token encryption key only to revoke the Okta refresh token on
  sign-out.
- Removing a staff member's role in the portal takes effect on the next service call. Disabling the user
  ends their session at the next request; an event hook can end it sooner.
- Rotating the token signing key: publish the new public key to every service, switch the issuer, then
  drop the old public key after the token lifetime. Refresh-token keys: put the new key first and keep
  the old one for the maximum session lifetime.
- `auth-core` must later store its sessions through `session-core` so there is one session system; until
  then both exist, with different timeouts and cookie names.

## 5. Open items

- Whether to drop the refresh token for internal users altogether (it is only used for revocation at
  sign-out now) and remove `RoleRefreshRequired` / `refresh_roles` / `SESSION_ROLE_REFRESH_SECONDS`.
- Where the Okta refresh token is best kept (here, encrypted, or in a vault) if the platform standard for
  secrets changes.
