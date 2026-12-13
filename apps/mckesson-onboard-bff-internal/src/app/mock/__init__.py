"""LOCAL ONLY: the mock staff sign-in and its in-memory staff (SIGNIN_GATEWAY=mock, local).

Not part of dev: the mock staff sign-in was removed in MPL-351. All mock code lives here:

* `users.py`: the mock staff, their roles and permissions, held in memory (no database rows).
* `federation.py`: a mock GET /auth/login that signs a mock staff member in with no Okta call.

Hooked in from `app.main` (the login route), `app.authz_wiring` (user id, staff row, permissions)
and `app.deps` (the staff context). Not for dev: do not merge this folder or those hooks.
"""
