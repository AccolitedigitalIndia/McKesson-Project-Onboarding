"""Setting and clearing the session cookie (shared by every login path)."""

from __future__ import annotations

from starlette.responses import Response

from auth_core.session_login.settings import Settings


def set_session_cookie(response: Response, settings: Settings, session_id: str) -> None:
    """HttpOnly, SameSite=Lax, Secure per config. The value is the only copy of the id."""
    response.set_cookie(
        settings.cookie_name,
        session_id,
        max_age=settings.session_absolute_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(settings.cookie_name, path="/")
