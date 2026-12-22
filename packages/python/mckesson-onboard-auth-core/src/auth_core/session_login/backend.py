"""Where a signed-in user's session lives: the seam between the Okta login and a session store.

The login routes (`auth_router`) and the request dependencies (`deps`) talk to a `SessionBackend`
and do not know how sessions are kept. `InMemoryBackend` (memory_backend.py) is the original
behaviour (process memory, tokens in the session). A backend that keeps sessions in a
database is supplied by the BFF that wants it (`install_session_login(..., backend=...)`), so
this package carries no database dependency.

Pending logins (state, nonce, PKCE verifier) are not part of this seam: they stay on the
`SessionStore` for every backend.
"""

from __future__ import annotations

from typing import Protocol

from auth_core.oidc import AuthContext
from auth_core.session_login.dpop import DPoPKey
from auth_core.session_login.oidc_client import TokenSet


class LoginRefused(Exception):
    """The sign-in was verified but may not start a session (the callback answers a generic 403).

    The reason is for the backend's own log; it must never reach the browser.
    """


# The `LoginRefused` message for a sign-in refused because the person holds no role yet. The router
# refuses it like any other failure (no session; the failure screen with a reference tagged
# `NO_ROLE_TAG`, so support can tell it from a wrong password); the backend that raises it and the
# routers that read it share this one constant.
REFUSED_NO_ROLE = "no_role"


class SessionBackend(Protocol):
    """Start, read and end a session for the cookie value the browser holds."""

    def cookie_max_age(self) -> int:
        """Lifetime of the session cookie, in seconds."""
        ...

    async def login(
        self,
        claims: dict[str, object],
        tokens: TokenSet,
        *,
        dpop_key: DPoPKey | None = None,
    ) -> str:
        """Start a session for a verified sign-in; return the cookie value.

        `claims` are the verified ID-token claims. Raises `LoginRefused` when the user may not
        sign in. Raises `HTTPException` (503) when the store cannot answer.
        """
        ...

    async def authenticate(self, cookie: str) -> AuthContext:
        """The signed-in user for this cookie, or `HTTPException` (401, 403 or 503)."""
        ...

    async def logout(self, cookie: str) -> None:
        """End the session; revoke what the identity provider issued for it."""
        ...

    async def session_status(self, cookie: str, *, extend: bool) -> dict[str, int]:
        """Seconds left before the session times out (the sign-in timeout warning).

        `extend=False` only reads: polling it must not keep an idle session alive, and a session
        that is over answers 401. `extend=True` is "stay signed in": it counts as activity.
        The keys are those of `deps.session_status`: idleExpiresIn, absoluteExpiresIn, expiresIn
        and warningSeconds.
        """
        ...
