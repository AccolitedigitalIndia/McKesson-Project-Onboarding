"""UserService: what it logs (and what it must not), and how it shapes the inactivity report.

The repository is mocked, so these run without a database. The rule under test: a structured log
event is written after a real success only, carries ids, field names and ``duration_ms``, and never
an email or a name. Context goes in fields, not in the event name.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import create_autospec

import pytest
from mckesson_db.constants import SUPER_TENANT_UID, UserStatus
from sqlalchemy.exc import IntegrityError

from app.errors import ApiError, InactiveDaysRequiredError
from app.repository import BounceOutcome, BounceResult, StatusResult, UserRepository
from app.schemas import UserCreate
from app.service import UserService
from testing.helpers import events

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
UID = uuid.uuid4()
TENANT = uuid.uuid4()
EMAIL = "pat.private@example.com"


def make_user(status: str = "active", **extra: Any) -> Any:
    fields: dict[str, Any] = {
        "uid": UID,
        "user_type": "internal",
        "email": EMAIL,
        "display_name": "Pat Private",
        "status": status,
        "last_login_at": None,
        "created_at": NOW,
        "updated_at": NOW,
        "created_by": None,
        "updated_by": None,
        "addon_info": None,
        "tenant_links": [],
    }
    fields.update(extra)
    return SimpleNamespace(**fields)


@pytest.fixture
def repo() -> Any:
    return create_autospec(UserRepository, instance=True)


@pytest.fixture
def service(repo: Any) -> UserService:
    return UserService(repo)


def with_default(repo: Any, days: int | None) -> UserService:
    return UserService(repo, inactive_days_default=days)


async def test_create_logs_ids_and_never_the_email_or_name(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.create.return_value = make_user()
    body = UserCreate(user_type="internal", email=EMAIL, display_name="Pat Private")

    await service.create(body, None)

    assert events(logs) == [
        {"event": "user_created", "user_uid": UID, "user_type": "internal"},
    ]
    assert EMAIL not in repr(logs)
    assert "Pat Private" not in repr(logs)


async def test_update_logs_field_names_only(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.update.return_value = make_user()

    await service.update(UID, {"email": EMAIL, "display_name": "Pat Private"}, None)

    assert events(logs) == [
        {"event": "user_updated", "user_uid": UID, "fields": ["display_name", "email"]}
    ]
    assert EMAIL not in repr(logs)


async def test_update_logs_nothing_for_an_unknown_user_or_an_empty_patch(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.update.return_value = None
    assert await service.update(UID, {"display_name": "x"}, None) is None
    repo.update.return_value = make_user()
    await service.update(UID, {}, None)

    assert logs == []


async def test_a_status_change_is_logged(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.set_status.return_value = StatusResult(make_user("disabled"), changed=True)

    await service.set_status(UID, UserStatus.DISABLED, None)

    assert events(logs) == [
        {"event": "user_status_changed", "user_uid": UID, "new_status": "disabled"}
    ]


async def test_setting_the_status_a_user_already_has_logs_nothing(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    """The repository wrote nothing; a log line would claim a transition that never happened."""
    user = make_user("disabled")
    repo.set_status.return_value = StatusResult(user, changed=False)

    assert await service.set_status(UID, UserStatus.DISABLED, None) is user
    assert logs == []


async def test_the_status_of_an_unknown_user_is_none_and_silent(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.set_status.return_value = StatusResult(None, changed=False)

    assert await service.set_status(UID, UserStatus.ACTIVE, None) is None
    assert logs == []


async def test_status_does_not_read_the_user_first(service: UserService, repo: Any) -> None:
    """Deciding from a read before the write is racy: the repository reports what it changed."""
    repo.set_status.return_value = StatusResult(make_user(), changed=True)

    await service.set_status(UID, UserStatus.DISABLED, None)

    repo.get.assert_not_called()


async def test_tenant_added_and_removed_are_logged_on_success_only(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.add_tenant.return_value = None
    repo.remove_tenant.return_value = False
    await service.add_tenant(UID, TENANT, None)
    await service.remove_tenant(UID, TENANT)
    assert logs == []

    repo.add_tenant.return_value = make_user()
    repo.remove_tenant.return_value = True
    await service.add_tenant(UID, TENANT, None)
    await service.remove_tenant(UID, TENANT)
    assert events(logs) == [
        {"event": "tenant_added", "user_uid": UID, "tenant_uid": TENANT},
        {"event": "tenant_removed", "user_uid": UID, "tenant_uid": TENANT},
    ]


class _Violation(Exception):
    def __init__(self, constraint: str) -> None:
        super().__init__("violates " + constraint)
        self.constraint_name = constraint


def _integrity(constraint: str) -> IntegrityError:
    return IntegrityError("INSERT ...", {"email": EMAIL}, _Violation(constraint))


async def test_a_bad_actor_on_the_primary_contact_is_422_at_once_without_a_retry(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.put_primary_contact.side_effect = _integrity("user_created_by_fk")

    with pytest.raises(ApiError) as caught:
        await service.put_primary_contact(
            TENANT, email=EMAIL, display_name="Pat", current_user_uid=None, actor=uuid.uuid4()
        )

    assert (caught.value.status_code, caught.value.code) == (422, "actor_not_found")
    assert repo.put_primary_contact.await_count == 1  # retrying cannot make the actor exist
    assert EMAIL not in repr(logs)


async def test_another_violation_is_retried_once_then_mapped(
    service: UserService, repo: Any
) -> None:
    repo.put_primary_contact.side_effect = _integrity("user_external_email_idx")

    with pytest.raises(ApiError) as caught:
        await service.put_primary_contact(
            TENANT, email=EMAIL, display_name="Pat", current_user_uid=None, actor=None
        )

    assert (caught.value.status_code, caught.value.code) == (409, "email_conflict")
    assert repo.put_primary_contact.await_count == 2


async def test_okta_details_update_logs_field_names(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.update_okta.return_value = make_user()

    await service.update_okta(UID, {"okta_user_id": "00u1", "okta_status": "ACTIVE"}, None)

    assert events(logs) == [
        {
            "event": "user_okta_details_updated",
            "user_uid": UID,
            "fields": ["okta_status", "okta_user_id"],
        }
    ]
    assert "00u1" not in repr(logs)


@pytest.mark.parametrize(
    "outcome",
    [BounceOutcome.RECORDED, BounceOutcome.OLDER_IGNORED, BounceOutcome.BEFORE_CLEAR_IGNORED],
)
async def test_bounce_outcomes_are_one_event_with_the_outcome_as_a_field(
    service: UserService, repo: Any, logs: list[dict[str, Any]], outcome: BounceOutcome
) -> None:
    user = make_user("invited")
    repo.mark_invitation_bounced.return_value = BounceResult(user, outcome)

    assert await service.record_invitation_bounce(EMAIL, "evt-1", None, None) is user

    assert events(logs) == [
        {"event": "invitation_bounce_processed", "user_uid": UID, "outcome": outcome.value}
    ]
    assert EMAIL not in repr(logs)


async def test_bounce_without_a_pending_invitation_is_none_and_silent(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.mark_invitation_bounced.return_value = BounceResult(None, BounceOutcome.NOT_FOUND)

    assert await service.record_invitation_bounce(EMAIL, "evt-1", None, None) is None
    assert logs == []


async def test_bounce_on_a_user_without_addon_info_warns_and_is_none(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.mark_invitation_bounced.return_value = BounceResult(
        make_user("invited"), BounceOutcome.NO_ADDON_INFO
    )

    assert await service.record_invitation_bounce(EMAIL, "evt-1", None, None) is None

    [entry] = logs
    assert entry["log_level"] == "warning"
    assert entry["event"] == "invitation_bounce_not_recorded"
    assert entry["user_uid"] == UID and entry["reason"] == "no_addon_info"


async def test_clearing_a_bounce_logs_only_when_the_user_exists(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.clear_invitation_bounce.return_value = None
    assert await service.clear_invitation_bounce(UID, None) is None
    assert logs == []

    repo.clear_invitation_bounce.return_value = make_user()
    await service.clear_invitation_bounce(UID, None)
    assert events(logs) == [{"event": "invitation_bounce_cleared", "user_uid": UID}]


async def test_inactive_report_ages_are_counted_from_the_same_instant_as_the_cutoff(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    older = TENANT
    newer = uuid.uuid4()
    user = make_user(
        tenant_links=[
            SimpleNamespace(tenant_uid=newer, created_at=NOW),
            SimpleNamespace(tenant_uid=older, created_at=NOW - timedelta(days=5)),
        ]
    )
    since = datetime.now(UTC) - timedelta(days=120, hours=1)
    repo.list_inactive.return_value = ([(user, since)], 1)

    report = await service.list_inactive(days=90, user_type=None, limit=50, offset=0)

    passed_now = repo.list_inactive.await_args.kwargs["now"]
    assert (report.days, report.total, report.limit, report.offset) == (90, 1, 50, 0)
    [item] = report.items
    assert item.days_inactive == (passed_now - since).days == 120
    assert item.inactive_since == since
    assert item.tenant_uids == [older, newer]  # oldest membership first, as in UserOut
    assert events(logs) == [
        {"event": "inactive_users_listed", "days": 90, "total": 1, "returned": 1}
    ]
    assert EMAIL not in repr(logs)


async def test_inactive_report_uses_the_configured_window_when_the_caller_gives_none(
    repo: Any,
) -> None:
    repo.list_inactive.return_value = ([], 0)

    report = await with_default(repo, 60).list_inactive(
        days=None, user_type=None, limit=50, offset=0
    )

    assert report.days == 60
    assert repo.list_inactive.await_args.kwargs["days"] == 60


async def test_a_days_the_caller_gives_beats_the_configured_window(repo: Any) -> None:
    repo.list_inactive.return_value = ([], 0)

    report = await with_default(repo, 60).list_inactive(days=7, user_type=None, limit=50, offset=0)

    assert report.days == 7
    assert repo.list_inactive.await_args.kwargs["days"] == 7


async def test_with_no_days_and_no_configured_window_nothing_is_guessed(repo: Any) -> None:
    with pytest.raises(InactiveDaysRequiredError):
        await with_default(repo, None).list_inactive(days=None, user_type=None, limit=50, offset=0)
    repo.list_inactive.assert_not_called()


async def test_super_tenant_grants_and_removals_are_logged_with_the_actor(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    actor = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
    repo.add_tenant.return_value = make_user()
    repo.remove_tenant.return_value = True
    await service.add_tenant(UID, SUPER_TENANT_UID, actor)
    await service.remove_tenant(UID, SUPER_TENANT_UID, actor)
    flagged = [
        e for e in events(logs, timed=False) if e["event"].startswith("super_tenant_member_")
    ]
    assert flagged == [
        {
            "event": "super_tenant_member_added",
            "user_uid": UID,
            "tenant_uid": SUPER_TENANT_UID,
            "actor_uid": actor,
        },
        {
            "event": "super_tenant_member_removed",
            "user_uid": UID,
            "tenant_uid": SUPER_TENANT_UID,
            "actor_uid": actor,
        },
    ]


async def test_marking_a_user_invited_logs_the_transition_only_when_it_happened(
    service: UserService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.mark_invited.return_value = StatusResult(make_user("invited"), changed=True)
    await service.mark_invited(UID, None)
    assert events(logs) == [
        {
            "event": "user_status_changed",
            "user_uid": UID,
            "old_status": "pending_approval",
            "new_status": "invited",
        }
    ]
    assert EMAIL not in repr(logs)

    logs.clear()
    repo.mark_invited.return_value = StatusResult(make_user("invited"), changed=False)
    await service.mark_invited(UID, None)  # a retry
    repo.mark_invited.return_value = StatusResult(None, changed=False)
    assert await service.mark_invited(UID, None) is None
    assert logs == []
