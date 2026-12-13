"""LOCAL ONLY: the mock sign-in and its in-memory users (SIGNIN_GATEWAY=mock, ENVIRONMENT=local).

Not part of dev: the mock sign-in was removed in MPL-351. Everything mock lives in this folder:

* `users.py`: the mock users, their customer and permissions, held in memory (no database rows).
* `gateway.py`: the mock IdentityGateway the sign-in screens use (fixed password and code).

Hooked in from `app.signin` (gateway choice), `app.authz_wiring` (user id and permissions) and
`app.access` (customer). Not for dev: do not merge this folder or those hooks.
"""
