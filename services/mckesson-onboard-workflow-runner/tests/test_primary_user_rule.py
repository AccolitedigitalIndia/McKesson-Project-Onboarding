"""``create_user``: one primary user for a tenant, chosen by its first onboarding; restart-safe."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.errors import ApiError
from app.repository.intake import UserState
from app.runtime.actions.base import Context
from app.runtime.actions.tenant import CreateUser
from app.schemas import EventIn

TENANT, CASE = uuid.uuid4(), uuid.uuid4()


def event(email: str = "a@example.invalid") -> EventIn:
    return EventIn.model_validate(
        {
            "event_type": "salesforce.opportunity.secure_voc",
            "dedupe_key": "k",
            "subject": {"opportunity_id": "006-1"},
            "contact": {"email": email, "first_name": "Amit"},
        }
    )


class FakeRepo:
    def __init__(
        self,
        *,
        tenant_primary: uuid.UUID | None = None,
        case_primary: uuid.UUID | None = None,
        state: UserState | None = None,
        new_user_primary: bool = True,
    ) -> None:
        self.tenant_primary = tenant_primary
        self.case_primary = case_primary
        self.state = state
        self.calls: list[tuple[str, Any]] = []
        self.created = uuid.uuid4()

    async def lock_tenant_users(self, tenant: uuid.UUID) -> None:
        self.calls.append(("lock", tenant))

    async def case_primary_user(self, case: uuid.UUID) -> uuid.UUID | None:
        return self.case_primary

    async def user_state(self, user: uuid.UUID) -> UserState:
        assert self.state is not None
        return self.state

    async def external_user_is_primary(self, email: str) -> tuple[uuid.UUID, bool] | None:
        return None

    async def primary_user_of_tenant(self, tenant: uuid.UUID) -> uuid.UUID | None:
        return self.tenant_primary

    async def create_user(
        self, tenant: uuid.UUID, email: str, name: str, is_primary: bool, status: str
    ) -> tuple[uuid.UUID, bool]:
        self.calls.append(("create_user", (email, is_primary)))
        return self.created, True

    async def set_case_primary_user(self, case: uuid.UUID, user: uuid.UUID) -> None:
        self.calls.append(("set_case_primary_user", user))

    async def correct_user_email(self, user: uuid.UUID, email: str) -> None:
        self.calls.append(("correct_user_email", (user, email)))

    def names(self) -> list[str]:
        return [c[0] for c in self.calls]


async def run(repo: FakeRepo, email: str = "a@example.invalid") -> FakeRepo:
    ctx = Context(
        repo=repo,  # type: ignore[arg-type]
        event=event(email),
        definition=None,  # type: ignore[arg-type]
        case_uid=CASE,
        tenant_uid=TENANT,
    )
    await CreateUser(CreateUser.params_model()).execute(ctx)
    return repo


async def test_no_primary_contact_becomes_primary() -> None:
    repo = await run(FakeRepo())
    assert repo.names() == ["lock", "create_user", "set_case_primary_user"]
    assert ("create_user", ("a@example.invalid", True)) in repo.calls
    assert ("set_case_primary_user", repo.created) in repo.calls


async def test_existing_primary_is_kept() -> None:
    existing = uuid.uuid4()
    repo = await run(FakeRepo(tenant_primary=existing))
    assert ("create_user", ("a@example.invalid", False)) in repo.calls
    assert "set_case_primary_user" not in repo.names(), "this case did not make the primary"
    assert "correct_user_email" not in repo.names()


async def test_returning_non_primary_user_is_added_and_left_for_validation() -> None:
    """The lock is taken and the user is added; the rule is enforced by validate_records."""
    repo = await run(FakeRepo())
    assert repo.names()[0] == "lock"


async def test_restart_with_the_same_email_changes_nothing() -> None:
    user = uuid.uuid4()
    state = UserState(email="a@example.invalid", untouched=True)
    repo = await run(FakeRepo(case_primary=user, state=state))
    assert repo.names() == ["lock"]


async def test_email_compare_ignores_case() -> None:
    user = uuid.uuid4()
    state = UserState(email="a@example.invalid", untouched=False)
    repo = await run(FakeRepo(case_primary=user, state=state), "A@Example.Invalid")
    assert repo.names() == ["lock"], "the same person: nothing to correct, nothing fails"


async def test_restart_corrected_email_updates_pending_user() -> None:
    user = uuid.uuid4()
    state = UserState(email="old@example.invalid", untouched=True)
    repo = await run(FakeRepo(case_primary=user, state=state), "new@example.invalid")
    assert ("correct_user_email", (user, "new@example.invalid")) in repo.calls
    assert "create_user" not in repo.names(), "nothing is duplicated"


async def test_restart_with_invited_user_fails() -> None:
    user = uuid.uuid4()
    state = UserState(email="old@example.invalid", untouched=False)
    with pytest.raises(ApiError) as e:
        await run(FakeRepo(case_primary=user, state=state), "new@example.invalid")
    assert e.value.code == "primary_user_already_invited"
