"""The caller of a database-backed session carries the id of its ``user_session`` row."""

from __future__ import annotations

import uuid

from auth_core.oidc import AuthContext

from session_login.resolvers import caller_from_context


def _context(**extra: object) -> AuthContext:
    return AuthContext(
        user_id="u1",
        org_id="",
        email="",
        groups=[],
        is_internal=True,
        user_uid=uuid.uuid4(),
        **extra,
    )  # type: ignore[arg-type]


def test_the_caller_names_the_session_row_of_the_cookie() -> None:
    session = uuid.uuid4()
    assert caller_from_context(_context(session_uid=session)).session_uid == session


def test_a_bearer_token_has_no_session_row() -> None:
    assert caller_from_context(_context()).session_uid is None
