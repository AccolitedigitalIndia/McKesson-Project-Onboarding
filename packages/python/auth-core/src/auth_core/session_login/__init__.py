"""Server-side Okta login shared by the BFFs.

The backend does the OIDC code exchange (with the client secret), keeps the
tokens in a server-side session, and the browser only holds an HttpOnly cookie.
Each BFF gets its own cookie name and its own Okta app through its own env.
"""

from auth_core.session_login.auth_router import build_auth_router
from auth_core.session_login.deps import (
    CurrentSession,
    auth_context_from_session,
    optional_session,
    require_same_origin,
    resolve_session,
)
from auth_core.session_login.install import init_session_login, install_session_login
from auth_core.session_login.sessions import InMemorySessionStore, Session, SessionStore
from auth_core.session_login.settings import ConfigError, Settings

__all__ = [
    "ConfigError",
    "CurrentSession",
    "InMemorySessionStore",
    "Session",
    "SessionStore",
    "Settings",
    "auth_context_from_session",
    "build_auth_router",
    "init_session_login",
    "install_session_login",
    "optional_session",
    "require_same_origin",
    "resolve_session",
]
