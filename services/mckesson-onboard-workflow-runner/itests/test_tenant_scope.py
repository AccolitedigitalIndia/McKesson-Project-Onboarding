"""Which cases and tasks a caller's tenants may reach (ADR-0008, stage 2).

A BFF sends the caller's tenants in ``X-Tenant-Scope``; the worker applies ``tenant_scope``: a
member of the super tenant sees every case, anyone else the cases their tenants own, and no
tenants (or no header) means nothing. Uses the fixtures of ``test_event_api``: a published
workflow, each test in a rolled-back savepoint.
"""

from __future__ import annotations

import uuid

import httpx
from mckesson_db.permission_matrix import VIEW_ALL_IN_TENANT
from sqlalchemy.ext.asyncio import AsyncConnection

from app.callers import EVENT_SOURCE
from itests.helpers import ALL_PERMISSIONS
from itests.test_evaluation import begin
from itests.test_event_api import (  # noqa: F401  (fixtures)
    SUPER_SCOPE,
    build_client,
    event,
    post,
    start_event,
)
from itests.test_tasks import RELEASED, approve_body, make_task

PS = "00000000-0000-0000-0000-000000020000"  # Provider Solutions, owns the cases of phase 1
SES = "00000000-0000-0000-0000-000000030000"  # another internal tenant
# The tenant scope is the first rule; inside it the caller's roles decide (app.visibility).
# These tests are about the scope, so the person is an Onboarding Team Lead.
ONBOARDING_LEAD = "00000000-0000-0000-0002-000000000102"
# the Team Lead holds the view-all permission (VIS_0001), which is what lets them see every case
AS_LEAD = {
    "actor": ONBOARDING_LEAD,
    "also_permitted": frozenset({ONBOARDING_LEAD}),
    "permissions": ALL_PERMISSIONS | {VIEW_ALL_IN_TENANT},
}


async def two_cases(api: httpx.AsyncClient, conn: AsyncConnection) -> tuple[str, str, str, str]:
    """A Provider Solutions case and an SES case, each with an open task: case, task, case, task."""
    ps_case, ses_case = await begin(api, "006-scope-ps"), await begin(api, "006-scope-ses")
    await conn.exec_driver_sql(
        f"UPDATE runtime.onboarding_case SET owning_tenant_uid = '{SES}' WHERE uid = '{ses_case}'"
    )
    return (
        ps_case,
        await make_task(conn, ps_case, event_type=RELEASED),
        ses_case,
        await make_task(conn, ses_case, event_type=RELEASED),
    )


def open_ids(response: httpx.Response) -> set[str]:
    assert response.status_code == 200, response.text
    return {t["task_id"] for t in response.json()}


async def test_a_case_is_owned_by_provider_solutions_when_it_starts(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-scope-owner")
    owner = (
        await db.exec_driver_sql(
            f"SELECT owning_tenant_uid::text FROM runtime.onboarding_case WHERE uid = '{case}'"
        )
    ).scalar_one()
    assert owner == PS


async def test_a_caller_sees_only_the_tasks_of_the_cases_their_tenants_own(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as admin:
        _, ps_task, _, ses_task = await two_cases(admin, db)
    async with build_client(db, scope=PS, **AS_LEAD) as ps_user:
        assert open_ids(await ps_user.get("/tasks")) >= {ps_task}
        assert ses_task not in open_ids(await ps_user.get("/tasks"))
    async with build_client(db, scope=SES, **AS_LEAD) as ses_user:
        assert ses_task in open_ids(await ses_user.get("/tasks"))
        assert ps_task not in open_ids(await ses_user.get("/tasks"))
    async with build_client(
        db, scope=f"{PS},{SES}", **AS_LEAD
    ) as both:  # one person in two tenants
        assert {ps_task, ses_task} <= open_ids(await both.get("/tasks"))


async def test_a_member_of_the_super_tenant_sees_every_tenants_tasks(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as admin:
        _, ps_task, _, ses_task = await two_cases(admin, db)
        assert {ps_task, ses_task} <= open_ids(await admin.get("/tasks"))
    async with build_client(db, scope=f"{PS},{SUPER_SCOPE}", **AS_LEAD) as also_in_ps:
        assert {ps_task, ses_task} <= open_ids(await also_in_ps.get("/tasks"))


async def test_no_scope_means_no_tasks_never_all_of_them(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as admin:
        await two_cases(admin, db)
    for scope in (None, ""):  # no header at all, and an empty list of tenants
        async with build_client(db, scope=scope) as nobody:
            assert open_ids(await nobody.get("/tasks")) == set()
    async with build_client(db, scope="00000000-0000-0000-0000-0000000000aa") as stranger:
        assert open_ids(await stranger.get("/tasks")) == set()  # a tenant that owns nothing


async def test_a_malformed_scope_is_refused_without_echoing_it(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, scope="not-a-uuid") as caller:
        response = await caller.get("/tasks")
    assert response.status_code == 400
    assert "not-a-uuid" not in response.text


async def test_a_task_of_another_tenant_cannot_be_approved_and_looks_missing(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as admin:
        _, ps_task, _, ses_task = await two_cases(admin, db)
    async with build_client(db, scope=PS, **AS_LEAD) as ps_user:
        refused = await ps_user.post(f"/tasks/{ses_task}/approve", json=approve_body())
        missing = await ps_user.post(f"/tasks/{uuid.uuid4()}/approve", json=approve_body())
        # the same answer as for a task that does not exist: another tenant's is not revealed
        assert refused.status_code == missing.status_code == 404
        assert refused.json()["error"]["code"] == missing.json()["error"]["code"]
        approved = await ps_user.post(f"/tasks/{ps_task}/approve", json=approve_body())
        assert approved.status_code == 200
    async with build_client(db) as admin:  # the refused approval changed nothing
        still_open = (await admin.get("/tasks", params={"status": "open"})).json()
        assert ses_task in {t["task_id"] for t in still_open}
    async with build_client(db, scope=None) as nobody:
        assert (
            await nobody.post(f"/tasks/{ses_task}/approve", json=approve_body())
        ).status_code == 404


async def test_an_event_about_a_case_of_another_tenant_is_refused(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as admin:
        ps_case, _, ses_case, _ = await two_cases(admin, db)

    def validated(subject: dict[str, str]) -> dict[str, object]:
        return event("onboard.records.validated", subject, status="passed")

    async with build_client(db, scope=PS, **AS_LEAD) as ps_user:
        assert (await post(ps_user, validated({"onboarding_id": ses_case}))).status_code == 404
        by_opportunity = validated({"opportunity_id": "006-scope-ses"})
        assert (await post(ps_user, by_opportunity)).status_code == 404
        assert (await post(ps_user, validated({"onboarding_id": ps_case}))).status_code in (
            200,
            202,
        )


async def test_a_system_caller_with_no_person_behind_it_is_not_scoped(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as admin:
        _, _, ses_case, _ = await two_cases(admin, db)
    async with build_client(
        db, caller=EVENT_SOURCE
    ) as system:  # Salesforce, Okta: their key, no scope
        validated = event("onboard.records.validated", {"onboarding_id": ses_case}, status="passed")
        sent = await post(system, validated)
    assert sent.status_code in (200, 202)


async def _dead_letter(conn: AsyncConnection, case: str) -> str:
    uid = str(uuid.uuid4())
    await conn.exec_driver_sql(
        "INSERT INTO runtime.outbox_action (uid, created_by, updated_by, tenant_uid, "
        "onboarding_case_uid, action_type, payload, idempotency_key, status) "
        f"SELECT '{uid}', created_by, created_by, tenant_uid, uid, 'invite_user', '{{}}'::jsonb, "
        f"'scope:{uid}', 'dead_letter' FROM runtime.onboarding_case WHERE uid = '{case}'"
    )
    return uid


async def test_an_action_of_another_tenant_cannot_be_retried_and_looks_missing(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as admin:
        ps_case, _, ses_case, _ = await two_cases(admin, db)
    ps_action, ses_action = await _dead_letter(db, ps_case), await _dead_letter(db, ses_case)
    async with build_client(db, scope=PS, **AS_LEAD) as ps_user:
        refused = await ps_user.post(f"/outbox/{ses_action}/retry")
        assert refused.status_code == 404 and refused.json()["error"]["code"] == "action_not_found"
        assert (await ps_user.post(f"/outbox/{uuid.uuid4()}/retry")).status_code == 404
        assert (await ps_user.post(f"/outbox/{ps_action}/retry")).status_code == 200
    async with build_client(db, scope=None) as no_header:  # a caller that forgot the header
        assert (await no_header.post(f"/outbox/{ses_action}/retry")).status_code == 404
    async with build_client(db, scope=SUPER_SCOPE) as super_user:
        assert (await super_user.post(f"/outbox/{ses_action}/retry")).status_code == 200


async def test_a_bff_event_without_the_scope_header_is_refused_not_trusted(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The caller that forgot the header used to be treated as a system caller (fail open)."""
    async with build_client(db, scope=None) as no_header:
        refused = await post(no_header, start_event("006-nohdr"))
    assert refused.status_code == 400
    assert refused.json()["error"]["code"] == "tenant_scope_required"


async def test_a_system_event_needs_the_event_source_key_and_sends_no_scope(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, caller=EVENT_SOURCE, scope=None) as system:
        accepted = await post(system, start_event("006-sys"))
        assert accepted.status_code == 202, accepted.text
        # that key opens the event door and nothing else
        assert (await system.get("/tasks")).status_code == 403


async def test_an_empty_scope_cannot_send_any_event(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, scope="") as nobody:  # a blank header: a user with no tenants
        refused = await post(nobody, start_event("006-empty"))
    assert refused.status_code == 403, refused.text


async def test_a_start_event_lands_in_a_tenant_the_caller_may_see_or_nothing_is_kept(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """A new case is owned by Provider Solutions: SES staff may not start one, and the refused
    event is not kept (no inbox row, so the start event is not attached to the case).

    The tenant and the case themselves are made by user-service and case-service, which commit on
    their own, so they stay (both routes are idempotent: the start event sent again by an allowed
    caller finds them, and ``check_start_event`` does not take a case with no start event for an
    existing customer)."""
    async with build_client(db, scope=SES, **AS_LEAD) as ses_user:
        refused = await post(ses_user, start_event("006-ses-start"))
    assert refused.status_code == 404
    kept = (
        await db.exec_driver_sql(
            "SELECT count(*) FROM runtime.event_inbox "
            "WHERE payload->'subject'->>'opportunity_id' = '006-ses-start'"
        )
    ).scalar_one()
    assert kept == 0
    async with build_client(db, scope=PS, **AS_LEAD) as ps_user:
        assert (await post(ps_user, start_event("006-ps-start"))).status_code == 202
    async with build_client(db, scope=PS, **AS_LEAD) as ps_user:
        assert (await post(ps_user, start_event("006-ses-start"))).status_code == 202


async def test_a_refused_start_event_leaves_no_tenant_and_no_marker(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The owner of a new case is known before any action runs: a person whose scope excludes
    Provider Solutions is refused up front, so ``create_tenant`` never makes a tenant in the
    user-service (a rollback would not undo it) and no Salesforce account is marked."""
    body = start_event(
        "006-ses-leak",
        tenant={
            "code": "SESLEAK",
            "name": "Leak Co",
            "salesforce_account_id": "001-ses-leak",
        },
    )
    async with build_client(db, scope=SES) as ses_user:
        refused = await post(ses_user, body)
    assert refused.status_code == 404
    assert refused.json()["error"]["code"] == "onboarding_not_found"
    tenants = "SELECT count(*) FROM onboard.tenant WHERE tenant_code = 'SESLEAK'"
    markers = "SELECT count(*) FROM runtime.tenant_id WHERE id_value = '001-ses-leak'"
    assert (await db.exec_driver_sql(tenants)).scalar_one() == 0
    assert (await db.exec_driver_sql(markers)).scalar_one() == 0
    async with build_client(db, scope=PS) as ps_user:  # the same event from Provider Solutions
        assert (await post(ps_user, body)).status_code == 202
    assert (await db.exec_driver_sql(tenants)).scalar_one() == 1


async def test_a_repeated_dedupe_key_does_not_reveal_a_case_of_another_tenant(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as admin:
        first = start_event("006-dup")
        assert (await post(admin, first)).status_code == 202
    async with build_client(db, scope=SES, **AS_LEAD) as ses_user:
        again = await post(ses_user, first)
    assert again.status_code == 404
    async with build_client(db, scope=PS, **AS_LEAD) as ps_user:
        assert (await post(ps_user, first)).status_code == 200


async def test_a_scoped_caller_cannot_store_an_event_for_a_case_that_does_not_exist_yet(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """It would be attached to whichever case later starts with that opportunity."""
    future = event("onboard.records.validated", {"opportunity_id": "006-future"}, status="passed")
    async with build_client(db, scope=PS, **AS_LEAD) as ps_user:
        refused = await post(ps_user, future)
    assert refused.status_code == 404
    stored = (
        await db.exec_driver_sql(
            "SELECT count(*) FROM runtime.event_inbox WHERE payload->'subject'->>'opportunity_id' "
            "= '006-future'"
        )
    ).scalar_one()
    assert stored == 0
    async with build_client(db) as admin:  # the super tenant may (an event ahead of its start)
        assert (await post(admin, future)).status_code in (200, 202)
