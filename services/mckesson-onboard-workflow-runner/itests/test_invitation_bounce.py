"""An invitation bounce: which cases wait on the bounced person, and what each one gets (AC6).

Runs on the V2 workflow like ``test_workflow_v2.py`` (one rolled-back transaction, the controller,
the executor and the simulated adapters), and uses its helpers.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from app.callers import BFF_CUSTOMER, EVENT_SOURCE
from app.errors import ApiError
from app.repository.intake import IntakeRepository
from itests.helpers import (  # noqa: F401  (fixtures)
    build_client,
    client,
    db,
    event,
    post,
    sessions,
    settle,
)
from itests.test_workflow_v2 import (  # noqa: F401  (fixtures and helpers)
    SALES_REVIEW,
    answer,
    case_status,
    hibcc_has_a_hin,
    hold,
    open_tasks,
    released,
    rows,
    run_no,
    titled,
    to_review,
)
from testing.fake_user_service import FakeUserService


async def contact_of(db: AsyncConnection, case: str) -> uuid.UUID:  # noqa: F811
    """The primary contact the start event made for the case's tenant."""
    found = await rows(
        db,
        "SELECT ut.user_uid FROM onboard.user_tenant ut "
        "JOIN runtime.onboarding_case c ON c.tenant_uid = ut.tenant_uid "
        "JOIN onboard.user_addon_info a ON a.user_uid = ut.user_uid AND a.is_primary "
        f"WHERE c.uid = '{case}'",
    )
    assert len(found) == 1, found
    return uuid.UUID(str(found[0][0]))


async def waiting_cases(db: AsyncConnection, user: uuid.UUID) -> list[str]:  # noqa: F811
    """What the runner does: the user-service says the sites of the person and whether they are the
    primary contact (here the fake over the same database); the repository finds the cases."""
    membership = await FakeUserService(db).membership(user)
    sites = membership.tenant_uids if membership and membership.is_primary else ()
    async with sessions(db)() as session:
        return [str(c) for c in await IntakeRepository(session).cases_awaiting_invitation(sites)]


async def test_a_primary_contact_with_a_case_in_step_2_is_found(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-1")
    assert await waiting_cases(db, await contact_of(db, case)) == [case]


async def test_a_case_still_in_step_1_is_not_found(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await to_review(client, db, "bnc-2")
    assert await waiting_cases(db, await contact_of(db, case)) == []


async def test_a_case_after_the_customer_signed_in_is_not_found(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-3")
    assert (
        await post(client, event("portal.customer.signed_in", {"onboarding_id": case}))
    ).status_code == 202
    await settle(db, case)
    assert await waiting_cases(db, await contact_of(db, case)) == []


async def test_a_secondary_user_finds_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-4")
    user = await contact_of(db, case)
    await db.exec_driver_sql(
        f"UPDATE onboard.user_addon_info SET is_primary = false WHERE user_uid = '{user}'"
    )
    assert await waiting_cases(db, user) == []


async def test_a_user_with_two_cases_in_step_2_finds_both(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    first = await released(client, db, "bnc-5a")
    second = await released(client, db, "bnc-5b")
    user = await contact_of(db, first)  # the start events name the same contact: one user
    assert await contact_of(db, second) == user
    assert await waiting_cases(db, user) == sorted([first, second])


async def test_a_user_who_belongs_to_no_tenant_finds_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    await released(client, db, "bnc-5c")
    assert await waiting_cases(db, uuid.uuid4()) == []


async def test_a_cancelled_case_is_not_found(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await to_review(client, db, "bnc-6")
    done = await answer(client, db, case, SALES_REVIEW, "cancel", note="customer withdrew")
    assert done.status_code == 200
    await settle(db, case)
    assert await case_status(db, case) == "cancelled"
    assert await waiting_cases(db, await contact_of(db, case)) == []


async def test_a_case_on_hold_is_found(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-7")
    await hold(client, db, case)
    assert await waiting_cases(db, await contact_of(db, case)) == [case]


# ---------------------------------------------------------------- POST /invitation-bounces
BOUNCE_TASK = "The invitation bounced"


async def bounce(
    db: AsyncConnection,  # noqa: F811
    user: uuid.UUID,
    key: str = "okta-evt-1",
    *,
    caller: str = BFF_CUSTOMER,
    occurred_at: str = "2999-01-01T00:00:00Z",
) -> httpx.Response:
    """What the customer BFF sends once it has recorded a bounce: its own key. The time is
    required; the default is after every run of the step, so the bounce is never "too old"."""
    body: dict[str, str] = {
        "user_uid": str(user),
        "okta_event_id": key,
        "occurred_at": occurred_at,
    }
    async with build_client(db, caller=caller) as source:
        return await source.post("/invitation-bounces", json=body)


async def test_a_bounce_raises_the_bounce_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-10")
    response = await bounce(db, await contact_of(db, case))
    assert response.status_code == 200, response.text
    assert response.json() == {"case_uids": [case]}
    await settle(db, case)
    # who gets it is the workflow's business (test_workflow_v2 pins the role of the release)
    assert titled(await open_tasks(db, case), BOUNCE_TASK)


async def test_the_same_webhook_twice_makes_one_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-11")
    user = await contact_of(db, case)
    assert (await bounce(db, user)).status_code == 200
    assert (await bounce(db, user)).status_code == 200
    await settle(db, case)
    assert len(titled(await open_tasks(db, case), BOUNCE_TASK)) == 1
    assert await rows(
        db,
        "SELECT count(*) FROM runtime.event_inbox "
        f"WHERE onboarding_case_uid = '{case}' AND event_type = 'okta.invitation.bounced'",
    ) == [(1,)]


async def test_a_user_with_two_cases_in_step_2_gets_a_task_on_each(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    first = await released(client, db, "bnc-12a")
    second = await released(client, db, "bnc-12b")
    user = await contact_of(db, first)
    response = await bounce(db, user)
    assert sorted(response.json()["case_uids"]) == sorted([first, second])
    for case in (first, second):
        await settle(db, case)
        assert titled(await open_tasks(db, case), BOUNCE_TASK), case


async def test_a_case_in_step_1_gets_no_event_and_no_task_after_the_release(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await to_review(client, db, "bnc-13")
    response = await bounce(db, await contact_of(db, case))
    assert response.json() == {"case_uids": []}
    assert (await answer(client, db, case, SALES_REVIEW, "release")).status_code == 200
    await settle(db, case)
    assert not titled(await open_tasks(db, case), BOUNCE_TASK)
    assert await rows(
        db,
        "SELECT count(*) FROM runtime.event_inbox "
        f"WHERE onboarding_case_uid = '{case}' AND event_type = 'okta.invitation.bounced'",
    ) == [(0,)]


async def test_a_secondary_user_raises_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-14")
    user = await contact_of(db, case)
    await db.exec_driver_sql(
        f"UPDATE onboard.user_addon_info SET is_primary = false WHERE user_uid = '{user}'"
    )
    assert (await bounce(db, user)).json() == {"case_uids": []}
    await settle(db, case)
    assert not titled(await open_tasks(db, case), BOUNCE_TASK)


async def test_an_unknown_user_is_200_with_no_cases(
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    response = await bounce(db, uuid.uuid4())
    assert response.status_code == 200
    assert response.json() == {"case_uids": []}


async def test_the_staff_bff_key_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-15")
    response = await bounce(db, await contact_of(db, case), caller="bff-internal")
    assert response.status_code == 403


async def test_the_event_source_key_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """A stolen customer BFF key must not be the event door's key, and the reverse."""
    case = await released(client, db, "bnc-15b")
    response = await bounce(db, await contact_of(db, case), caller=EVENT_SOURCE)
    assert response.status_code == 403


async def test_the_customer_bff_key_does_not_open_the_event_door(
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    async with build_client(db, caller=BFF_CUSTOMER) as customer:
        response = await customer.post(
            "/events",
            json=event("portal.customer.signed_in", {"onboarding_id": str(uuid.uuid4())}),
        )
    assert response.status_code == 403


async def test_a_bounce_from_before_the_current_run_is_ignored(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """A late hook for the old address (the invitation was sent again since) is not a new bounce."""
    case = await released(client, db, "bnc-18")
    user = await contact_of(db, case)
    early = await bounce(db, user, "evt-old", occurred_at="2000-01-01T00:00:00Z")
    assert early.json() == {"case_uids": []}
    await settle(db, case)
    assert not titled(await open_tasks(db, case), BOUNCE_TASK)
    fresh = await bounce(db, user, "evt-new", occurred_at="2999-01-01T00:00:00Z")
    assert fresh.json() == {"case_uids": [case]}


async def test_a_bounce_after_the_customer_signed_in_makes_no_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-16")
    user = await contact_of(db, case)
    signed = event("portal.customer.signed_in", {"onboarding_id": case})
    assert (await post(client, signed)).status_code == 202
    await settle(db, case)
    assert (await bounce(db, user)).json() == {"case_uids": []}
    await settle(db, case)
    assert not titled(await open_tasks(db, case), BOUNCE_TASK)


async def test_correcting_the_address_restarts_step_2(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-17")
    assert (await bounce(db, await contact_of(db, case))).status_code == 200
    await settle(db, case)
    await db.exec_driver_sql(
        "UPDATE runtime.event_inbox SET received_at = received_at - interval '1 minute' "
        f"WHERE onboarding_case_uid = '{case}'"
    )
    done = await answer(client, db, case, BOUNCE_TASK, "corrected")
    assert done.status_code == 200, done.text
    await settle(db, case)
    assert await run_no(db, case, "S02") == 2
    assert not titled(await open_tasks(db, case), BOUNCE_TASK)


async def test_the_invitation_step_is_the_step_that_sends_the_invitation(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """``INVITATION_STEP_CODE`` is how a bounce finds its cases. If the workflow renumbers its steps
    this fails, instead of the match going quiet."""
    from sqlalchemy import text

    from app.repository.intake import INVITATION_STEP_CODE

    found = await db.execute(
        text(
            "SELECT DISTINCT s.code FROM config.workflow_step_action a "
            "JOIN config.workflow_step s ON s.uid = a.workflow_step_uid "
            "JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid "
            "JOIN config.workflow w ON w.uid = wv.workflow_uid "
            "WHERE a.action_type = 'invite_user' AND w.workflow_key = 'onboarding_v2'"
        )
    )
    assert [row[0] for row in found] == [INVITATION_STEP_CODE]


# ---------------------------------------------------------------- a bounce the runner missed
async def record_bounce(
    db: AsyncConnection,  # noqa: F811
    user: uuid.UUID,
    event_id: str,
    *,
    cleared: bool = False,
) -> None:
    """What the customer BFF writes on the contact when Okta reports a bounce."""
    cleared_at = "now() + interval '1 minute'" if cleared else "NULL"
    await db.exec_driver_sql(
        "UPDATE onboard.user_addon_info SET invitation_bounced_at = now(), "
        f"invitation_bounce_event_id = '{event_id}', "
        f"invitation_bounce_cleared_at = {cleared_at} WHERE user_uid = '{user}'"
    )


async def bounce_events(db: AsyncConnection, case: str) -> int:  # noqa: F811
    found = await rows(
        db,
        "SELECT count(*) FROM runtime.event_inbox WHERE onboarding_case_uid = "
        f"'{case}' AND event_type = 'okta.invitation.bounced'",
    )
    return int(found[0][0])


async def stray_bounce(db: AsyncConnection, event_id: str) -> uuid.UUID:  # noqa: F811
    """A contact no case waits on, whose bounce is on record and older than any other."""
    user = uuid.uuid4()
    email = f"stray-{user}@example.test"
    await db.exec_driver_sql(
        'INSERT INTO onboard."user" (uid, user_type, email, display_name) '
        f"VALUES ('{user}', 'external', '{email}', 'Stray')"
    )
    await db.exec_driver_sql(
        "INSERT INTO onboard.user_addon_info (user_uid, okta_login, invitation_bounced_at, "
        f"invitation_bounce_event_id) VALUES ('{user}', '{email}', "
        f"now() - interval '1 day', '{event_id}')"
    )
    return user


async def reconcile(db: AsyncConnection) -> int:  # noqa: F811
    from app.runtime.actions import default_factory as event_actions
    from app.runtime.bounces import reconcile_bounces

    return await reconcile_bounces(sessions(db), event_actions())


async def test_a_bounce_on_record_that_never_reached_the_case_is_passed_on(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """The BFF recorded the bounce, then the runner was down for its call: nothing was raised."""
    case = await released(client, db, "bnc-r1")
    await record_bounce(db, await contact_of(db, case), "evt-missed-1")
    assert await bounce_events(db, case) == 0

    assert await reconcile(db) >= 1
    await settle(db, case)

    assert await bounce_events(db, case) == 1
    assert titled(await open_tasks(db, case), "The invitation bounced")


async def test_reconciling_again_changes_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-r2")
    await record_bounce(db, await contact_of(db, case), "evt-missed-2")
    await reconcile(db)

    assert await reconcile(db) == 0
    assert await bounce_events(db, case) == 1


async def test_a_bounce_the_bff_already_passed_on_is_counted_once(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """The route and the reconciler use the same key (``<event id>:<case>``)."""
    case = await released(client, db, "bnc-r3")
    user = await contact_of(db, case)
    await record_bounce(db, user, "evt-both-3")
    now = "2099-01-01T00:00:00Z"
    body = {"user_uid": str(user), "okta_event_id": "evt-both-3", "occurred_at": now}
    async with build_client(db, caller=BFF_CUSTOMER) as bff:
        assert (await bff.post("/invitation-bounces", json=body)).status_code == 200

    assert await reconcile(db) == 0
    assert await bounce_events(db, case) == 1


async def test_a_bounce_cleared_by_a_later_send_is_not_passed_on(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-r4")
    await record_bounce(db, await contact_of(db, case), "evt-cleared-4", cleared=True)

    await reconcile(db)

    assert await bounce_events(db, case) == 0


async def test_a_long_list_of_old_bounces_does_not_hide_a_newer_one(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pages of one contact: the oldest bounce is a contact no case waits on, and the newer one
    behind it is still reached."""
    from app.runtime import bounces

    monkeypatch.setattr(bounces, "BATCH", 1)
    await stray_bounce(db, "evt-page-old")
    case = await released(client, db, "bnc-p1")
    await record_bounce(db, await contact_of(db, case), "evt-page-new")

    await reconcile(db)

    assert await bounce_events(db, case) == 1


async def test_a_contact_that_fails_does_not_stop_the_others(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stray contact with an older bounce comes first and fails; the real one is still done."""
    from app.runtime import bounces

    case = await released(client, db, "bnc-f1")
    await record_bounce(db, await contact_of(db, case), "evt-fail-2")
    bad_user = await stray_bounce(db, "evt-fail-1")
    real = bounces.raise_bounce

    async def flaky(repo, factory, *, user_uid, **rest):  # type: ignore[no-untyped-def]
        if user_uid == bad_user:
            raise ApiError(422, "unknown_event_type", "x")
        return await real(repo, factory, user_uid=user_uid, **rest)

    monkeypatch.setattr(bounces, "raise_bounce", flaky)

    assert await reconcile(db) >= 1

    assert await bounce_events(db, case) == 1


async def test_a_case_that_is_past_step_2_gets_no_late_bounce(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "bnc-r5")
    user = await contact_of(db, case)
    assert (
        await post(client, event("portal.customer.signed_in", {"onboarding_id": case}))
    ).status_code == 202
    await settle(db, case)
    await record_bounce(db, user, "evt-late-5")

    await reconcile(db)

    assert await bounce_events(db, case) == 0
