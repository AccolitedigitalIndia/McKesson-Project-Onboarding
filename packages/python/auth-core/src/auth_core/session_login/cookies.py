"""Setting and clearing the session cookie (shared by every login path)."""

from __future__ import annotations

from starlette.responses import Response

from auth_core.session_login.settings import Settings


def set_session_cookie(
    response: Response, settings: Settings, session_id: str, max_age: int | None = None
) -> None:
    """HttpOnly, SameSite=Lax, Secure per config. The value is the only copy of the id.

    `max_age` is the session backend's lifetime for the cookie; without it the login settings'
    absolute timeout is used (the in-memory sessions).
    """
    lifetime = settings.session_absolute_seconds if max_age is None else max_age
    response.set_cookie(
        settings.cookie_name,
        session_id,
        # No Max-Age: the browser keeps the cookie only until it is closed.
        max_age=lifetime if settings.session_cookie_persistent else None,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(settings.cookie_name, path="/")


# How long a hosted login may take; matches the pending-login lifetime in sessions.py.
LOGIN_BINDING_SECONDS = 600


def login_binding_cookie_name(settings: Settings) -> str:
    return f"{settings.cookie_name}-login"


def set_login_binding_cookie(response: Response, settings: Settings, state: str) -> None:
    """Ties a hosted login to the browser that started it (login CSRF protection).

    /auth/callback only accepts a state that matches this cookie, so a callback
    URL captured by someone else cannot sign this browser in. SameSite=Lax is
    required: the callback arrives as a top-level navigation from Okta.
    """
    response.set_cookie(
        login_binding_cookie_name(settings),
        state,
        max_age=LOGIN_BINDING_SECONDS,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_login_binding_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(login_binding_cookie_name(settings), path="/")
