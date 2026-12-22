"""First-sign-in activation edges that need no database."""

from __future__ import annotations

import pytest
from app.data import onboard_users


async def test_without_a_database_nothing_happens() -> None:
    # DATABASE_URL is unset by the suite's autouse fixture.
    assert (
        await onboard_users.activate_invited_user(email="a@example.com", idp_user_id="00u1")
        is False
    )
    assert await onboard_users.is_already_linked("00u1") is False


async def test_a_database_error_never_breaks_sign_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:nothing@127.0.0.1:1/unreachable")
    monkeypatch.setenv("OIDC_ISSUER", "https://idp.example")
    assert (
        await onboard_users.activate_invited_user(email="a@example.com", idp_user_id="00u1")
        is False
    )
    assert await onboard_users.is_already_linked("00u1") is False


async def test_user_kind_without_a_database_is_none() -> None:
    assert await onboard_users.user_kind("a@example.com") is None


async def test_a_database_error_makes_user_kind_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:nothing@127.0.0.1:1/unreachable")
    monkeypatch.setenv("OIDC_ISSUER", "https://idp.example")
    assert await onboard_users.user_kind("a@example.com") == "unknown"


async def test_a_database_that_does_not_answer_in_time_makes_user_kind_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    class Hung:
        async def __aenter__(self) -> Hung:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

        async def execute(self, *args: object, **kwargs: object) -> object:
            await asyncio.sleep(30)  # the database never answers
            return []

    monkeypatch.setattr(onboard_users, "is_db_enabled", lambda: True)
    monkeypatch.setattr(onboard_users, "get_sessionmaker", lambda: lambda: Hung())
    monkeypatch.setattr(onboard_users, "KIND_LOOKUP_TIMEOUT_SECONDS", 0.05)

    assert await onboard_users.user_kind("a@example.com") == "unknown"


class _Rows:
    """A fake session that answers the combined lookup and counts the queries."""

    def __init__(self, rows: list[tuple[str, bool]]) -> None:
        self.rows = rows
        self.queries = 0

    def sessionmaker(self) -> object:
        outer = self

        class Session:
            async def __aenter__(self) -> Session:
                return self

            async def __aexit__(self, *exc: object) -> None:
                return None

            async def execute(self, *args: object, **kwargs: object) -> object:
                outer.queries += 1

                class Result:
                    def all(self_inner) -> list[tuple[str, bool]]:  # noqa: N805
                        return outer.rows

                return Result()

        return lambda: Session()


def _with_rows(monkeypatch: pytest.MonkeyPatch, rows: list[tuple[str, bool]]) -> _Rows:
    fake = _Rows(rows)
    monkeypatch.setattr(onboard_users, "is_db_enabled", lambda: True)
    monkeypatch.setattr(onboard_users, "get_sessionmaker", fake.sessionmaker)
    return fake


async def test_a_request_that_shares_its_lookup_asks_the_database_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _with_rows(monkeypatch, [("external", True)])

    onboard_users.share_lookup()
    assert await onboard_users.user_kind("a@example.com") == "external"
    assert await onboard_users.has_active_account("a@example.com") is True
    assert fake.queries == 1


async def test_without_share_lookup_each_question_is_its_own_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _with_rows(monkeypatch, [("external", False)])
    onboard_users._shared.set(None)

    assert await onboard_users.user_kind("a@example.com") == "external"
    assert await onboard_users.has_active_account("a@example.com") is False
    assert fake.queries == 2


async def test_an_invited_customer_is_external_but_not_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_rows(monkeypatch, [("external", False)])
    onboard_users.share_lookup()

    assert await onboard_users.user_kind("a@example.com") == "external"
    assert await onboard_users.has_active_account("a@example.com") is False


async def test_a_busy_lookup_pool_answers_unknown_without_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    fake = _with_rows(monkeypatch, [("external", True)])
    onboard_users._shared.set(None)
    monkeypatch.setattr(onboard_users, "_LOOKUP_SLOTS", asyncio.Semaphore(0))  # every slot taken

    assert await asyncio.wait_for(onboard_users.user_kind("a@example.com"), 1) == "unknown"
    assert await onboard_users.has_active_account("a@example.com") is None
    assert fake.queries == 0


async def test_sign_in_completion_may_use_the_reserved_slots_when_the_shared_ones_are_full(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    fake = _with_rows(monkeypatch, [("external", True)])
    onboard_users._shared.set(None)
    monkeypatch.setattr(onboard_users, "_LOOKUP_SLOTS", asyncio.Semaphore(0))  # shared: full
    monkeypatch.setattr(onboard_users, "_RESERVED_SLOTS", asyncio.Semaphore(1))

    with onboard_users.authenticated_lookup():
        assert await onboard_users.user_kind("a@example.com") == "external"
    assert await onboard_users.user_kind("a@example.com") == "unknown"  # a start is still shed
    assert fake.queries == 1


async def test_completion_is_shed_too_once_the_reserved_slots_are_also_full(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    _with_rows(monkeypatch, [("external", True)])
    onboard_users._shared.set(None)
    monkeypatch.setattr(onboard_users, "_LOOKUP_SLOTS", asyncio.Semaphore(0))
    monkeypatch.setattr(onboard_users, "_RESERVED_SLOTS", asyncio.Semaphore(0))

    with onboard_users.authenticated_lookup():
        assert await onboard_users.user_kind("a@example.com") == "unknown"


async def test_the_authenticated_flag_does_not_leak_out_of_its_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with onboard_users.authenticated_lookup():
        assert onboard_users._authenticated.get() is True
    assert onboard_users._authenticated.get() is False
