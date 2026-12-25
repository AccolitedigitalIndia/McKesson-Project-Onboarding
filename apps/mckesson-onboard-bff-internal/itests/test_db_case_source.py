"""`DbCaseSource` against a real database built by the migrations: the conditional-UPDATE assign,
the staff it offers and the sales rep."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from app.cases.acting import set_acting
from app.cases.db_source import (
    ASSIGNABLE_GROUP,
    SALES_REP_GROUP,
    DbCaseSource,
    extra_pool_tenants,
)
from app.cases.source import CaseActionRefusedError, CaseNotFoundError
from mckesson_db.access import tenant_scope
from mckesson_db.constants import (
    INTERNAL_TENANT_UID,
    PROVIDER_SOLUTIONS_TENANT_UID,
    SES_TENANT_UID,
)
from shared_api import StaffRole
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from structlog.testing import capture_logs
from testing.scope import EVERYTHING

PS = str(PROVIDER_SOLUTIONS_TENANT_UID)
SES = str(SES_TENANT_UID)

IDS = {
    "customer_type": "00000000-0000-0000-0dbc-000000000001",
    "workflow": "00000000-0000-0000-0dbc-000000000002",
    "version": "00000000-0000-0000-0dbc-000000000003",
    "practice": "00000000-0000-0000-0dbc-000000000004",
    "live": "00000000-0000-0000-0dbc-0000000000c1",
    "closed": "00000000-0000-0000-0dbc-0000000000c2",
    "trashed": "00000000-0000-0000-0dbc-0000000000c3",
    "system": "00000000-0000-0000-0dbc-0000000000c4",
    "ses_case": "00000000-0000-0000-0dbc-0000000000c5",
}
_GROUPS = (ASSIGNABLE_GROUP, SALES_REP_GROUP, "onboarding.team_lead")

_CONFIG = [
    "INSERT INTO config.customer_type (uid, created_by, updated_by, customer_type_key, name) "
    "VALUES (:customer_type, :s, :s, 'dbc_test', 'DbCaseSource test')",
    "INSERT INTO config.workflow (uid, created_by, updated_by, workflow_key, name, config_scope) "
    "VALUES (:workflow, :s, :s, 'dbc_test', 'DbCaseSource test', 'provider')",
    "INSERT INTO config.workflow_version (uid, created_by, updated_by, workflow_uid, version_no) "
    "VALUES (:version, :s, :s, :workflow, 1)",
    "INSERT INTO onboard.tenant (uid, tenant_code, tenant_type, name) "
    "VALUES (:practice, 'DBCTEST01', 'external', 'DB Test Practice')",
]
_CLEANUP = [
    "DELETE FROM runtime.task WHERE onboarding_case_uid IN "
    "(SELECT uid FROM runtime.onboarding_case WHERE opportunity_id LIKE 'dbc-%')",
    "DELETE FROM runtime.onboarding_case WHERE opportunity_id LIKE 'dbc-%'",
    "DELETE FROM config.workflow_version WHERE uid = :version",
    "DELETE FROM config.workflow WHERE uid = :workflow",
    "DELETE FROM config.customer_type WHERE uid = :customer_type",
    "DELETE FROM onboard.tenant WHERE uid = :practice",
]


async def _user(engine: AsyncEngine, email: str, roles: list[tuple[str, str]]) -> str:
    """An active internal user with (group, tenant) roles."""
    async with engine.begin() as c:
        uid = (
            await c.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                    "VALUES ('internal', :e, :e, 'active') RETURNING uid"
                ),
                {"e": email},
            )
        ).scalar_one()
        for tenant in dict.fromkeys(t for _, t in roles):
            await c.execute(
                text("INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)"),
                {"u": uid, "t": tenant},
            )
        for group, tenant in roles:
            await c.execute(
                text(
                    "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                    "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = :g"
                ),
                {"u": uid, "g": group, "t": tenant},
            )
    return str(uid)


async def _case(
    engine: AsyncEngine,
    key: str,
    *,
    created_by: str,
    status: str = "active",
    owning: str = PS,
    trashed: bool = False,
) -> str:
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO runtime.onboarding_case (uid, created_by, updated_by, tenant_uid, "
                "owning_tenant_uid, opportunity_id, customer_type_uid, workflow_version_uid, "
                "status, trashed_at) VALUES (:uid, :by, :by, :practice, :owning, :opp, "
                ":customer_type, :version, :status, "
                "CASE WHEN :trashed THEN now() ELSE NULL END)"
            ),
            {
                **IDS,
                "uid": IDS[key],
                "by": created_by,
                "owning": owning,
                "opp": f"dbc-{key}",
                "status": status,
                "trashed": trashed,
            },
        )
    return IDS[key]


@pytest_asyncio.fixture
async def world(engine: AsyncEngine) -> AsyncIterator[dict[str, str]]:
    """Groups, a practice, a team lead, a sales AE, specialists and cases."""
    async with engine.begin() as c:
        for group in _GROUPS:
            await c.execute(
                text(
                    "INSERT INTO onboard.auth_group (group_name, role_type) "
                    "VALUES (:g, 'internal') ON CONFLICT DO NOTHING"
                ),
                {"g": group},
            )
    people = {
        "lead": await _user(engine, "lead@dbc.test", [("onboarding.team_lead", PS)]),
        "rep": await _user(engine, "rep@dbc.test", [(SALES_REP_GROUP, PS)]),
        # Alice: specialist in Provider Solutions, team lead in SES (the SES row sorts first).
        "alice": await _user(
            engine, "alice@dbc.test", [("onboarding.team_lead", SES), (ASSIGNABLE_GROUP, PS)]
        ),
        "ses_only": await _user(engine, "ses@dbc.test", [(ASSIGNABLE_GROUP, SES)]),
    }
    # The `engine` fixture removes every user (the system user too), so a test user writes the
    # config rows; the team lead stands in for a creator who is not a Sales AE (a service user).
    params = {**IDS, "s": people["lead"]}
    async with engine.begin() as c:
        for statement in _CONFIG:
            await c.execute(text(statement), params)
    await _case(engine, "live", created_by=people["rep"])
    await _case(engine, "closed", created_by=people["rep"], status="complete")
    await _case(engine, "trashed", created_by=people["rep"], trashed=True)
    await _case(engine, "system", created_by=people["lead"])
    await _case(engine, "ses_case", created_by=people["rep"], owning=SES)
    yield people
    async with engine.begin() as c:
        for statement in _CLEANUP:
            await c.execute(text(statement), params)


async def test_assign_sets_the_owner(world: dict[str, str]) -> None:
    source = DbCaseSource()
    case = await source.assign_owner(IDS["live"], world["alice"], actor_id=world["lead"])
    assert case.owner_id == world["alice"]
    # The route answers with this record's owner (`ownerId`): it is what the database holds.
    [stored] = [c for c in await source.cases(EVERYTHING) if c.id == IDS["live"]]
    assert stored.owner_id == world["alice"]


@pytest.mark.parametrize(
    ("case_key", "owner_key", "reason"),
    [
        ("closed", "alice", "not_live"),
        ("live", "rep", "unknown_assignee"),  # not a specialist
        ("live", "ses_only", "unknown_assignee"),  # a specialist of another tenant
        ("ses_case", "alice", "unknown_assignee"),  # only a team lead in SES
    ],
)
async def test_assign_is_refused_and_logged(
    world: dict[str, str], case_key: str, owner_key: str, reason: str
) -> None:
    with capture_logs() as logs, pytest.raises(CaseActionRefusedError) as refused:
        await DbCaseSource().assign_owner(IDS[case_key], world[owner_key], actor_id=world["lead"])
    assert refused.value.reason == reason
    [line] = [e for e in logs if e["event"] == "case_assign_refused"]
    assert line["reason"] == reason
    assert "lookup_ms" in line


@pytest.mark.parametrize("case_id", [IDS["trashed"], str(uuid.uuid4())])
async def test_a_trashed_or_missing_case_is_not_found_and_logged(
    world: dict[str, str], case_id: str
) -> None:
    with capture_logs() as logs, pytest.raises(CaseNotFoundError):
        await DbCaseSource().assign_owner(case_id, world["alice"], actor_id=world["lead"])
    assert [e["reason"] for e in logs if e["event"] == "case_assign_refused"] == ["not_found"]


async def test_the_owner_pool_widens_to_the_mckesson_tenant_only_for_a_mckesson_assigner(
    engine: AsyncEngine, world: dict[str, str]
) -> None:
    """A McKesson specialist may own a Provider Solutions case only when the assigner's scope is
    the super tenant; a Provider Solutions scope or no scope at all refuses them."""
    mck = await _user(engine, "mck@dbc.test", [(ASSIGNABLE_GROUP, str(INTERNAL_TENANT_UID))])
    source = DbCaseSource()
    for scope in (tenant_scope([PROVIDER_SOLUTIONS_TENANT_UID]), None):
        with pytest.raises(CaseActionRefusedError) as refused:
            await source.assign_owner(IDS["live"], mck, actor_id=world["lead"], assigner=scope)
        assert refused.value.reason == "unknown_assignee"
    case = await source.assign_owner(IDS["live"], mck, actor_id=world["lead"], assigner=EVERYTHING)
    assert case.owner_id == mck


def test_only_a_super_tenant_scope_adds_a_tenant_to_the_pool() -> None:
    assert extra_pool_tenants(EVERYTHING) == {INTERNAL_TENANT_UID}
    assert extra_pool_tenants(tenant_scope([PROVIDER_SOLUTIONS_TENANT_UID])) == frozenset()
    assert extra_pool_tenants(None) == frozenset()


async def test_the_case_page_opens_with_what_the_queue_row_gives(world: dict[str, str]) -> None:
    """No contacts, history, tasks or review in the database yet: the page still opens. The case
    is read by its id, not by reading every case."""
    source = DbCaseSource()
    with capture_logs() as logs:
        extras = await source.case_extras(IDS["live"])
        tasks = await source.tasks(IDS["live"])
    assert extras.contacts == () and extras.activity == () and extras.release is None
    assert list(tasks) == []
    assert [e["found"] for e in logs if e["event"] == "case_read"] == [True, True]
    assert not [e for e in logs if e["event"] == "case_list_read"]


@pytest.mark.parametrize("case_id", [IDS["trashed"], str(uuid.uuid4()), "not-a-uuid"])
async def test_the_case_page_of_a_trashed_or_missing_case_is_not_found(
    world: dict[str, str], case_id: str
) -> None:
    source = DbCaseSource()
    with pytest.raises(CaseNotFoundError):
        await source.case_extras(case_id)
    with pytest.raises(CaseNotFoundError):
        await source.tasks(case_id)


async def test_staff_are_offered_in_every_tenant_where_they_are_specialists(
    world: dict[str, str],
) -> None:
    staff = {s.id: s for s in await DbCaseSource().staff()}
    alice = staff[world["alice"]]
    assert alice.assignable_in(PROVIDER_SOLUTIONS_TENANT_UID)
    assert not alice.assignable_in(SES_TENANT_UID)
    assert staff[world["ses_only"]].assignable_in(SES_TENANT_UID)


async def test_the_rep_is_the_creator_only_when_a_sales_ae(world: dict[str, str]) -> None:
    cases = {c.id: c for c in await DbCaseSource().cases(EVERYTHING)}
    assert cases[IDS["live"]].sales_rep_id == world["rep"]
    assert cases[IDS["system"]].sales_rep_id is None
    # The rep is a Sales AE of Provider Solutions, not of SES, which owns this case.
    assert cases[IDS["ses_case"]].sales_rep_id is None
    assert IDS["trashed"] not in cases


# ───────────────────────── Sales review, release and the Review & release data ─────────────────
_FIELDS = {
    "legal": ("dbc_legal_name", "Legal name", "text", "internal", False),
    "secret": ("dbc_tax_id", "Tax id", "text", "internal", True),
    "restricted": ("dbc_credit", "Credit line", "text", "restricted", False),
    "npi": ("dbc_npi_result", "Npi result", "json", "internal", False),
}


async def _review_task(
    engine: AsyncEngine,
    case: str,
    by: str,
    *,
    status: str = "open",
    outcome: str | None = None,
    completed_by: str | None = None,
    event: str = "command_center.case.released",
    answer: str = "release",
) -> None:
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO runtime.task (created_by, updated_by, tenant_uid, "
                "onboarding_case_uid, title, status, for_role, for_user_type, outcome, "
                "completed_by, completed_at, answers) "
                "VALUES (:by, :by, :practice, :case, 'Sales review', :status, :role, "
                "'internal', :outcome, :completed_by, "
                "CASE WHEN :status = 'done' THEN now() ELSE NULL END, "
                "CAST(:answers AS jsonb))"
            ),
            {
                "by": by,
                "practice": IDS["practice"],
                "case": case,
                "status": status,
                "role": SALES_REP_GROUP,
                "outcome": outcome,
                "completed_by": completed_by,
                "answers": json.dumps(
                    [
                        {"status": answer, "label": "Release", "event": event},
                        {"status": "cancel", "label": "Cancel"},
                    ]
                ),
            },
        )


async def _value(
    engine: AsyncEngine, case: str, by: str, key: str, source: str, **column: object
) -> None:
    (name, label, kind, sensitivity, pii) = _FIELDS[key]
    async with engine.begin() as c:
        field = (
            await c.execute(
                text(
                    "INSERT INTO config.data_field (created_by, updated_by, field_key, label, "
                    "data_type, writer_role, sensitivity, is_pii) VALUES (:by, :by, :k, :l, :t, "
                    "'system', :s, :p) ON CONFLICT (field_key) DO UPDATE SET label = :l "
                    "RETURNING uid"
                ),
                {"by": by, "k": name, "l": label, "t": kind, "s": sensitivity, "p": pii},
            )
        ).scalar_one()
        column_name, value = next(iter(column.items()))
        await c.execute(
            text(
                "INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, "
                "onboarding_case_uid, data_field_uid, version_no, source, "
                f"{column_name}) VALUES (:by, :by, :practice, :case, :field, 1, :source, "
                f"{'CAST(:v AS jsonb)' if column_name == 'value_json' else ':v'})"
            ),
            {
                "by": by,
                "practice": IDS["practice"],
                "case": case,
                "field": field,
                "source": source,
                "v": value,
            },
        )


@pytest_asyncio.fixture
async def review_rows(engine: AsyncEngine, world: dict[str, str]) -> AsyncIterator[None]:
    yield
    async with engine.begin() as c:
        await c.execute(
            text(
                "DELETE FROM runtime.onboarding_case_value WHERE data_field_uid IN "
                "(SELECT uid FROM config.data_field WHERE field_key LIKE 'dbc\\_%')"
            )
        )
        await c.execute(text("DELETE FROM config.data_field WHERE field_key LIKE 'dbc\\_%'"))


async def test_a_case_with_an_open_sales_review_awaits_it_until_it_is_released(
    engine: AsyncEngine, world: dict[str, str], review_rows: None
) -> None:
    await _review_task(engine, IDS["live"], world["lead"])
    source = DbCaseSource()
    [waiting] = [c for c in await source.cases(EVERYTHING) if c.id == IDS["live"]]
    assert waiting.awaiting_sales_review and waiting.status.value == "ready_for_review"
    assert waiting.sales_rep_id == world["rep"], "the creator is the rep"
    # a case with no Sales task waits for no one
    [other] = [c for c in await source.cases(EVERYTHING) if c.id == IDS["system"]]
    assert not other.awaiting_sales_review


async def test_the_person_who_released_the_case_is_its_rep_afterwards(
    engine: AsyncEngine, world: dict[str, str], review_rows: None
) -> None:
    await _review_task(
        engine,
        IDS["system"],
        world["lead"],
        status="done",
        outcome="release",
        completed_by=world["rep"],
    )
    [released] = [c for c in await DbCaseSource().cases(EVERYTHING) if c.id == IDS["system"]]
    assert not released.awaiting_sales_review
    assert released.sales_rep_id == world["rep"]


async def test_a_rerun_or_a_name_in_place_of_a_person_does_not_make_a_rep(
    engine: AsyncEngine, world: dict[str, str], review_rows: None
) -> None:
    await _review_task(
        engine,
        IDS["system"],
        world["lead"],
        status="done",
        outcome="rerun",
        completed_by=world["rep"],
    )
    await _review_task(
        engine,
        IDS["system"],
        world["lead"],
        status="done",
        outcome="release",
        completed_by="console",
    )
    [case] = [c for c in await DbCaseSource().cases(EVERYTHING) if c.id == IDS["system"]]
    assert case.sales_rep_id is None


async def test_the_review_shows_only_fields_that_may_be_shown(
    engine: AsyncEngine, world: dict[str, str], review_rows: None
) -> None:
    lead = world["lead"]
    await _review_task(engine, IDS["live"], lead)
    await _value(engine, IDS["live"], lead, "legal", "sales", value_text="Acme Pharmacy")
    await _value(engine, IDS["live"], lead, "secret", "sales", value_text="12-3456789")
    await _value(engine, IDS["live"], lead, "restricted", "sales", value_text="5000000")
    await _value(
        engine,
        IDS["live"],
        lead,
        "npi",
        "lookup",
        value_json='{"found": false, "system": "npi"}',
    )
    set_acting(uuid.UUID(world["rep"]), frozenset({PROVIDER_SOLUTIONS_TENANT_UID}))
    with capture_logs() as logs:
        extras = await DbCaseSource().case_extras(IDS["live"])
    assert extras.release is not None
    shown = {f.label: (f.opportunity, f.external) for f in extras.release.fields}
    assert shown["Legal name"] == ("Acme Pharmacy", "Acme Pharmacy")
    assert "Tax id" not in shown and "Credit line" not in shown, "personal or restricted"
    assert shown["NPI registry"] == ("Submitted", "Not found")
    assert [i.field for i in extras.release.issues] == ["NPI registry"]
    line = [e for e in logs if e["event"] == "release_review_read"]
    assert len(line) == 1 and line[0]["fields"] == 2
    assert "Acme" not in str(logs), "customer data is never logged"


async def test_a_case_that_is_not_awaiting_review_has_no_review_data(
    engine: AsyncEngine, world: dict[str, str], review_rows: None
) -> None:
    await _value(engine, IDS["system"], world["lead"], "legal", "sales", value_text="Acme")
    assert (await DbCaseSource().case_extras(IDS["system"])).release is None


async def test_the_release_is_found_by_its_event_whatever_the_answer_is_named(
    engine: AsyncEngine, world: dict[str, str], review_rows: None
) -> None:
    await _review_task(
        engine,
        IDS["system"],
        world["lead"],
        status="done",
        outcome="released",
        completed_by=world["rep"],
        answer="released",
    )
    [case] = [c for c in await DbCaseSource().cases(EVERYTHING) if c.id == IDS["system"]]
    assert case.sales_rep_id == world["rep"]


async def test_a_similar_event_name_does_not_await_a_release(
    engine: AsyncEngine, world: dict[str, str], review_rows: None
) -> None:
    await _review_task(engine, IDS["live"], world["lead"], event="command_center.case.released_x")
    [case] = [c for c in await DbCaseSource().cases(EVERYTHING) if c.id == IDS["live"]]
    assert not case.awaiting_sales_review


async def test_the_review_is_read_only_inside_the_callers_tenants(
    engine: AsyncEngine, world: dict[str, str], review_rows: None
) -> None:
    await _review_task(engine, IDS["live"], world["lead"])
    await _value(engine, IDS["live"], world["lead"], "legal", "sales", value_text="Acme")
    source = DbCaseSource()
    set_acting(uuid.UUID(world["rep"]), frozenset({SES_TENANT_UID}))  # another tenant
    assert (await source.case_extras(IDS["live"])).release is None
    set_acting(uuid.UUID(world["rep"]), frozenset())  # no tenants means nothing
    assert (await source.case_extras(IDS["live"])).release is None
    set_acting(uuid.UUID(world["rep"]), frozenset({INTERNAL_TENANT_UID}))  # the super tenant
    assert (await source.case_extras(IDS["live"])).release is not None


async def test_the_list_holds_only_the_cases_of_the_scope(world: dict[str, str]) -> None:
    from mckesson_db.access import tenant_scope

    source = DbCaseSource()
    ps = {c.id for c in await source.cases(tenant_scope([PROVIDER_SOLUTIONS_TENANT_UID]))}
    assert IDS["live"] in ps and IDS["ses_case"] not in ps
    ses = {c.id for c in await source.cases(tenant_scope([SES_TENANT_UID]))}
    assert ses == {IDS["ses_case"]}
    assert await source.cases(tenant_scope([])) == [], "no tenants means nothing"
    assert IDS["ses_case"] in {c.id for c in await source.cases(EVERYTHING)}


async def _revoke(engine: AsyncEngine, user_uid: str, group: str) -> None:
    async with engine.begin() as c:
        await c.execute(
            text(
                "UPDATE onboard.user_group SET is_active = false WHERE user_uid = :u "
                "AND group_uid = (SELECT uid FROM onboard.auth_group WHERE group_name = :g)"
            ),
            {"u": user_uid, "g": group},
        )


async def test_a_revoked_specialist_is_neither_offered_nor_assigned(
    engine: AsyncEngine, world: dict[str, str]
) -> None:
    source = DbCaseSource()
    bob = await _user(engine, "bob@example.com", [(ASSIGNABLE_GROUP, PS)])
    await _revoke(engine, bob, ASSIGNABLE_GROUP)

    staff = {s.id: s for s in await source.staff()}
    # still listed, so a case they own shows their name, but with nothing to act with
    assert staff[bob].roles == ()
    assert staff[bob].assignable_tenant_uids == frozenset()
    assert PROVIDER_SOLUTIONS_TENANT_UID in staff[world["alice"]].assignable_tenant_uids
    with pytest.raises(CaseActionRefusedError) as refused:
        await source.assign_owner(IDS["live"], bob, actor_id=world["lead"])
    assert refused.value.reason == "unknown_assignee"
    case = await source.assign_owner(IDS["live"], world["alice"], actor_id=world["lead"])
    assert case.owner_id == world["alice"]


async def test_a_revoked_role_leaves_the_other_roles_in_place(
    engine: AsyncEngine, world: dict[str, str]
) -> None:
    await _revoke(engine, world["alice"], ASSIGNABLE_GROUP)
    source = DbCaseSource()

    [alice] = [s for s in await source.staff() if s.id == world["alice"]]
    assert alice.roles == (StaffRole.onboarding_team_lead,)
    assert alice.assignable_tenant_uids == frozenset()


async def test_a_revoked_sales_ae_is_no_longer_the_sales_rep(
    engine: AsyncEngine, world: dict[str, str]
) -> None:
    source = DbCaseSource()
    [before] = [c for c in await source.cases(EVERYTHING) if c.id == IDS["live"]]
    assert before.sales_rep_id == world["rep"]

    await _revoke(engine, world["rep"], SALES_REP_GROUP)

    [after] = [c for c in await source.cases(EVERYTHING) if c.id == IDS["live"]]
    assert after.sales_rep_id is None


async def test_an_inactive_group_gives_no_role_and_no_assignment(
    engine: AsyncEngine, world: dict[str, str]
) -> None:
    async def set_active(active: bool) -> None:
        async with engine.begin() as c:
            await c.execute(
                text("UPDATE onboard.auth_group SET is_active = :a WHERE group_name = :g"),
                {"a": active, "g": ASSIGNABLE_GROUP},
            )

    source = DbCaseSource()
    await set_active(False)
    try:
        [alice] = [s for s in await source.staff() if s.id == world["alice"]]
        assert StaffRole.onboarding_specialist not in alice.roles
        assert alice.assignable_tenant_uids == frozenset()
        with pytest.raises(CaseActionRefusedError) as refused:
            await source.assign_owner(IDS["live"], world["alice"], actor_id=world["lead"])
        assert refused.value.reason == "unknown_assignee"
    finally:
        await set_active(True)
