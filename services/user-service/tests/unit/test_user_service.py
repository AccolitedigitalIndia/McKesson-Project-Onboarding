"""UserService: what it logs (and what it must not), and how it shapes the inactivity report.

The repository is mocked, so these run without a database. The rule under test: a log line is
written after a real success only, carries ids and field names, and never an email or a name.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import create_autospec

import pytest
from mckesson_db.constants import UserStatus

from app.errors import InactiveDaysRequiredError
from app.repository import BounceOutcome, BounceResult, UserRepository
from app.schemas import UserCreate
from app.service import UserService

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


@pytest.fixture(autouse=True)
def capture(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="user_service")


def lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "user_service"]


async def test_create_logs_ids_and_never_the_email_or_name(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.create.return_value = make_user()
    body = UserCreate(user_type="internal", email=EMAIL, display_name="Pat Private")

    await service.create(body, None)

    assert lines(caplog) == [f"user_created user_uid={UID} user_type=internal"]
    assert EMAIL not in caplog.text
    assert "Pat Private" not in caplog.text


async def test_update_logs_field_names_only(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.update.return_value = make_user()

    await service.update(UID, {"email": EMAIL, "display_name": "Pat Private"}, None)

    assert lines(caplog) == [f"user_updated user_uid={UID} fields=display_name,email"]
    assert EMAIL not in caplog.text


async def test_update_logs_nothing_for_an_unknown_user_or_an_empty_patch(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.update.return_value = None
    assert await service.update(UID, {"display_name": "x"}, None) is None
    repo.update.return_value = make_user()
    await service.update(UID, {}, None)

    assert lines(caplog) == []


async def test_status_change_is_logged_with_before_and_after(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.get.return_value = make_user("active")
    repo.set_status.return_value = make_user("disabled")

    await service.set_status(UID, UserStatus.DISABLED, None)

    assert lines(caplog) == [f"user_status_changed user_uid={UID} from=active to=disabled"]


async def test_setting_the_status_a_user_already_has_logs_nothing(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """The repository skips the write; a log line would claim a transition that never happened."""
    repo.get.return_value = make_user("disabled")
    repo.set_status.return_value = make_user("disabled")

    user = await service.set_status(UID, UserStatus.DISABLED, None)

    assert user is not None
    assert lines(caplog) == []


async def test_status_of_an_unknown_user_is_none_and_not_written(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.get.return_value = None

    assert await service.set_status(UID, UserStatus.ACTIVE, None) is None
    repo.set_status.assert_not_called()
    assert lines(caplog) == []


async def test_tenant_added_and_removed_are_logged_on_success_only(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.add_tenant.return_value = None
    repo.remove_tenant.return_value = False
    await service.add_tenant(UID, TENANT, None)
    await service.remove_tenant(UID, TENANT)
    assert lines(caplog) == []

    repo.add_tenant.return_value = make_user()
    repo.remove_tenant.return_value = True
    await service.add_tenant(UID, TENANT, None)
    await service.remove_tenant(UID, TENANT)
    assert lines(caplog) == [
        f"tenant_added user_uid={UID} tenant_uid={TENANT}",
        f"tenant_removed user_uid={UID} tenant_uid={TENANT}",
    ]


async def test_okta_details_update_logs_field_names(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.update_okta.return_value = make_user()

    await service.update_okta(UID, {"okta_user_id": "00u1", "okta_status": "ACTIVE"}, None)

    assert lines(caplog) == [
        f"user_okta_details_updated user_uid={UID} fields=okta_status,okta_user_id"
    ]
    assert "00u1" not in caplog.text


@pytest.mark.parametrize(
    "outcome",
    [BounceOutcome.RECORDED, BounceOutcome.OLDER_IGNORED, BounceOutcome.BEFORE_CLEAR_IGNORED],
)
async def test_bounce_outcomes_are_logged_and_the_user_is_returned(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture, outcome: BounceOutcome
) -> None:
    user = make_user("invited")
    repo.mark_invitation_bounced.return_value = BounceResult(user, outcome)

    assert await service.record_invitation_bounce(EMAIL, "evt-1", None, None) is user

    assert lines(caplog) == [f"invitation_bounce_{outcome.value} user_uid={UID}"]
    assert EMAIL not in caplog.text


async def test_bounce_without_a_pending_invitation_is_none_and_silent(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.mark_invitation_bounced.return_value = BounceResult(None, BounceOutcome.NOT_FOUND)

    assert await service.record_invitation_bounce(EMAIL, "evt-1", None, None) is None
    assert lines(caplog) == []


async def test_bounce_on_a_user_without_addon_info_warns_and_is_none(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.mark_invitation_bounced.return_value = BounceResult(
        make_user("invited"), BounceOutcome.NO_ADDON_INFO
    )

    assert await service.record_invitation_bounce(EMAIL, "evt-1", None, None) is None

    [record] = [r for r in caplog.records if r.name == "user_service"]
    assert record.levelno == logging.WARNING
    assert record.getMessage() == (
        f"invitation_bounce_not_recorded user_uid={UID} reason=no_addon_info"
    )


async def test_clearing_a_bounce_logs_only_when_the_user_exists(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.clear_invitation_bounce.return_value = None
    assert await service.clear_invitation_bounce(UID, None) is None
    assert lines(caplog) == []

    repo.clear_invitation_bounce.return_value = make_user()
    await service.clear_invitation_bounce(UID, None)
    assert lines(caplog) == [f"invitation_bounce_cleared user_uid={UID}"]


async def test_inactive_report_ages_are_counted_from_the_same_instant_as_the_cutoff(
    service: UserService, repo: Any, caplog: pytest.LogCaptureFixture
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
    [line] = lines(caplog)
    assert line.startswith("inactive_users_listed days=90 total=1 returned=1 duration_ms=")
    assert EMAIL not in caplog.text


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
