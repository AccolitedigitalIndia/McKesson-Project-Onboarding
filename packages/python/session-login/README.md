# session-login

The database sign-in backend shared by both BFFs: `SessionCoreBackend` plugs `session-core` into
`auth-core`'s server-side login, `find_login_user` matches a verified Okta sign-in to an
`onboard.user` row (never creating one), and `select.py` chooses `SESSION_BACKEND=db|memory`
(default `db`; `memory` is refused unless `ENVIRONMENT` is `local`, `development` or `dev`).

Each BFF passes its own service-token issuer name and sessionmaker to `build_session_backend`.
`auth_core` and `onboard_logging` are not installed: the host app puts them on `sys.path`.
