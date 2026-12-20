"""Who may add an existing contact to a customer's tenant (ADR-0008).

There is one external user per email. A system event (Salesforce) and a member of the super tenant
may add a contact who already has an account, for another customer, to the new customer's tenant.
An event a signed-in person with a LIMITED scope posts may not: it is refused with 409
``contact_exists_elsewhere`` before ``create_tenant`` has made a tenant in the user-service. A new
contact is made for every kind of caller. Uses the fixtures of
``test_event_api`` (a published workflow, each test in a rolled-back savepoint).
"""

from __future__ import annotations

import uuid

import pytest
import structlog.testing
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.callers import EVENT_SOURCE
from app.errors import ApiError
from app.identity import Contact
from app.repository.intake import IntakeRepository
from app.routes.events import _refuse_existing_contact
from app.schemas import EventIn
from app.tenant_code import tenant_code_for
from itests.helpers import EMAIL, build_client, post, start_event
from testing.fake_user_service import FakeUserService

PS = "00000000-0000-0000-0000-000000020000"  # Provider Solutions, owns the cases of phase 1

TENANTS_OF_CONTACT = (
    'SELECT count(*) FROM onboard.user_tenant ut JOIN onboard."user" u ON u.uid = ut.user_uid '
    "WHERE lower(u.email) = lower('{email}')"
)


async def _first_customer(db: AsyncConnection) -> None:
    """A system event makes customer A and its contact."""
    async with build_client(db, caller=EVENT_SOURCE, scope=None) as system:
        assert (await post(system, start_event("006-link-a"))).status_code == 202
    assert (await db.exec_driver_sql(TENANTS_OF_CONTACT.format(email=EMAIL))).scalar_one() == 1


async def test_a_scoped_persons_start_event_may_not_add_an_existing_contact_to_a_customer(
    db: AsyncConnection,
) -> None:
    await _first_customer(db)
    body = start_event("006-link-b")
    async with build_client(db, scope=PS) as person:
        refused = await post(person, body)
    assert refused.status_code == 409
    error = refused.json()["error"]
    assert error["code"] == "contact_exists_elsewhere"
    assert (
        EMAIL not in refused.text and "006-link-a" not in refused.text
    )  # no email, no other tenant
    # refused BEFORE any action: no tenant, no marker, no case, the contact is still in one tenant
    code = tenant_code_for("006-link-b")
    tenants = f"SELECT count(*) FROM onboard.tenant WHERE tenant_code = '{code}'"
    markers = "SELECT count(*) FROM runtime.tenant_id WHERE id_value = '001-006-link-b'"
    cases = "SELECT count(*) FROM runtime.onboarding_case WHERE opportunity_id = '006-link-b'"
    for sql in (tenants, markers, cases):
        assert (await db.exec_driver_sql(sql)).scalar_one() == 0, sql
    assert (await db.exec_driver_sql(TENANTS_OF_CONTACT.format(email=EMAIL))).scalar_one() == 1


async def test_a_system_event_adds_the_existing_contact_and_logs_the_link(
    db: AsyncConnection,
) -> None:
    await _first_customer(db)
    with structlog.testing.capture_logs() as logs:
        async with build_client(db, caller=EVENT_SOURCE, scope=None) as system:
            accepted = await post(system, start_event("006-link-b"))
    assert accepted.status_code == 202, accepted.text
    assert (await db.exec_driver_sql(TENANTS_OF_CONTACT.format(email=EMAIL))).scalar_one() == 2
    linked = [e for e in logs if e["event"] == "tenant_member_linked"]
    assert len(linked) == 1
    line = linked[0]
    assert line["caller_kind"] == "system" and line["log_level"] == "info"
    assert line["tenant_uid"] == accepted.json()["tenant_uid"]
    assert line["user_uid"] and line["event_ref"]
    assert EMAIL not in str(logs) and "Patel" not in str(logs)  # ids only (ADR-0005)


async def test_a_member_of_the_super_tenant_may_add_the_existing_contact(
    db: AsyncConnection,
) -> None:
    """The super tenant sees every tenant anyway, and the Workflow Test Console starts the hero
    customer again and again: its person (scope: everything) is not refused."""
    await _first_customer(db)
    async with build_client(db) as admin:  # the default client: a person with the super scope
        accepted = await post(admin, start_event("006-link-b"))
    assert accepted.status_code == 202, accepted.text
    assert (await db.exec_driver_sql(TENANTS_OF_CONTACT.format(email=EMAIL))).scalar_one() == 2


async def test_a_persons_start_event_makes_a_new_contact(
    db: AsyncConnection,
) -> None:
    await _first_customer(db)
    new_email = "someone.new@example.invalid"
    body = start_event("006-link-c")
    body["contact"] = {"email": new_email, "first_name": "New", "last_name": "Person"}
    async with build_client(db, scope=PS) as person:
        accepted = await post(person, body)
    assert accepted.status_code == 202, accepted.text
    assert (await db.exec_driver_sql(TENANTS_OF_CONTACT.format(email=new_email))).scalar_one() == 1
    assert (await db.exec_driver_sql(TENANTS_OF_CONTACT.format(email=EMAIL))).scalar_one() == 1


async def test_the_second_line_refuses_a_link_for_a_scoped_person_that_reaches_the_action(
    db: AsyncConnection,
) -> None:
    """``IntakeRepository.create_user(allow_link=False)`` refuses on its own, for a path that did
    not go through the route check."""
    await _first_customer(db)
    directory = FakeUserService(db)
    other_tenant, _ = await directory.create_tenant("LINK_OTHER", "Link Other")
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        repo = IntakeRepository(session, identity=directory)
        with pytest.raises(ApiError) as refused:
            await repo.create_user(
                other_tenant,
                EMAIL,
                "Dr",
                True,
                "pending_approval",
                allow_link=False,
                caller_kind="scoped_person",
            )
    assert refused.value.code == "contact_exists_elsewhere"
    assert (await db.exec_driver_sql(TENANTS_OF_CONTACT.format(email=EMAIL))).scalar_one() == 1


class ContactWithoutTenant:
    """A user-service whose contact has no tenant (an earlier try of the same event made the user
    and was rolled back before the tenant link)."""

    def __init__(self) -> None:
        self.uid = uuid.uuid4()
        self.linked: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def find_external_user(self, email: str) -> Contact:
        return Contact(self.uid, (), "pending_approval")

    async def add_user_to_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> None:
        self.linked.append((user_uid, tenant_uid))


async def test_a_contact_with_no_tenant_is_not_a_link_so_a_retry_succeeds(
    db: AsyncConnection,
) -> None:
    directory = ContactWithoutTenant()
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        repo = IntakeRepository(session, identity=directory)  # type: ignore[arg-type]
        tenant = uuid.uuid4()
        got = await repo.create_user(
            tenant,
            EMAIL,
            "Dr",
            True,
            "pending_approval",
            allow_link=False,
            caller_kind="scoped_person",
        )
    assert got == (directory.uid, False)
    assert directory.linked == [(directory.uid, tenant)]


async def test_the_route_check_lets_the_contact_of_the_events_own_tenant_through(
    db: AsyncConnection,
) -> None:
    """The retry of a start event whose earlier try made the tenant (and its marker) and the
    contact: the contact is in the event's own tenant, so there is no link to refuse. Another
    opportunity (another tenant) is refused."""
    await _first_customer(db)
    directory = FakeUserService(db)
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        repo = IntakeRepository(session, identity=directory)
        await _refuse_existing_contact(repo, EventIn.model_validate(start_event("006-link-a")))
        with pytest.raises(ApiError) as refused:
            await _refuse_existing_contact(repo, EventIn.model_validate(start_event("006-link-b")))
    assert refused.value.code == "contact_exists_elsewhere"
