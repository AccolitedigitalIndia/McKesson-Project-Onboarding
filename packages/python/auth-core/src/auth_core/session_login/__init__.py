"""Server-side Okta login shared by the BFFs.

The backend does the OIDC code exchange (with the client secret), keeps the
tokens in a server-side session, and the browser only holds an HttpOnly cookie.
Each BFF gets its own cookie name and its own Okta app through its own env.
"""

from auth_core.session_login.auth_router import build_auth_router
from auth_core.session_login.cookies import clear_session_cookie, set_session_cookie
from auth_core.session_login.deps import (
    CurrentSession,
    SessionLoginState,
    auth_context_from_session,
    optional_session,
    peek_session,
    require_same_origin,
    resolve_session,
    session_status,
)
from auth_core.session_login.install import init_session_login, install_session_login
from auth_core.session_login.reference import new_reference
from auth_core.session_login.sessions import InMemorySessionStore, Session, SessionStore
from auth_core.session_login.settings import ConfigError, Settings, signin_gateway

__all__ = [
    "ConfigError",
    "CurrentSession",
    "InMemorySessionStore",
    "Session",
    "SessionStore",
    "Settings",
    "SessionLoginState",
    "auth_context_from_session",
    "build_auth_router",
    "clear_session_cookie",
    "init_session_login",
    "install_session_login",
    "new_reference",
    "optional_session",
    "peek_session",
    "require_same_origin",
    "resolve_session",
    "session_status",
    "set_session_cookie",
    "signin_gateway",
]
