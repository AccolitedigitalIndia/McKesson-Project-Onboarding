"""The admin proxy's allow-list of query parameters (no database, no network).

The staff list is limited to staff by two things: the proxy sets ``user_type=internal``, and a
caller may not send ``user_type`` or ``email`` at all. If either becomes an allowed parameter,
the caller's value would be quietly replaced (or a lookup by address opened), so this test fails
first and whoever adds it has to decide that on purpose."""

from __future__ import annotations

from app.routes.admin import _QUERY_PARAMS


def test_a_caller_cannot_choose_the_kind_of_user_or_look_up_by_address() -> None:
    assert "user_type" not in _QUERY_PARAMS
    assert "email" not in _QUERY_PARAMS


def test_the_parameters_the_staff_pages_use_are_allowed() -> None:
    assert {"q", "limit", "offset", "user_uid", "status"} <= _QUERY_PARAMS
