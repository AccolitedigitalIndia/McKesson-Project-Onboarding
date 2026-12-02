"""The errors this package raises. Callers turn them into HTTP answers; nothing here is HTTP."""

from __future__ import annotations

import uuid


class AuthConfigError(ValueError):
    """A setting is missing or has a value that cannot be used. The message names the setting,
    never a value that could be a secret."""


class InvalidServiceToken(Exception):
    """A service token failed verification. The message never says which check failed."""


class InvalidOktaToken(Exception):
    """An Okta access token failed verification. The message never says which check failed."""


class OktaUnavailable(Exception):
    """Okta's key set could not be fetched (network or outage). Not the token's fault and
    retryable: the caller answers 503, not a refusal."""


class SessionInvalid(Exception):
    """The session does not exist, has expired, or its user may no longer sign in."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class RoleRefreshRequired(Exception):
    """An internal user's permissions are older than the refresh interval.

    Not a failure of the session: call ``SessionService.refresh_roles(session_uid, claims,
    user_uid)`` with the user's current Okta claims (the ids are on this exception), or send the
    user to sign in again.
    """

    def __init__(self, session_uid: uuid.UUID, user_uid: uuid.UUID) -> None:
        super().__init__("role refresh required")
        self.session_uid = session_uid
        self.user_uid = user_uid


class NotActive(Exception):
    """The user is not ``active`` (invited or disabled): a sign-in never activates an account."""


class NoRole(Exception):
    """The user's groups or role grant no permission: no session is created."""


class NoTenant(Exception):
    """An external user belongs to no tenant."""


class TooManyTenants(Exception):
    """The user belongs to more tenants than one service token may list."""
