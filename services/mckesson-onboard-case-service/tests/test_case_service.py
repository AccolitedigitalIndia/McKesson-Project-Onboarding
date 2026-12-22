"""Rules of the case service with the repository replaced by a fake: no database."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

import pytest

from app.errors import ApiError
from app.repository import CaseRef, CaseRow, DataField
from app.schemas import AccountIn, AccountsPut, IdentifiersPut
from app.service import CaseService

CASE = uuid.uuid4()
TENANT = uuid.uuid4()


@dataclass
class FakeRepo:
    customer_type: uuid.UUID | None = field(default_factory=uuid.uuid4)
    version: uuid.UUID | None = field(default_factory=uuid.uuid4)
    owners: dict[str, uuid.UUID] = field(default_factory=dict)
    fields: dict[str, DataField] = field(default_factory=dict)
    committed: int = 0
    written: list[str] = field(default_factory=list)

    async def lock_case(self, case_uid: uuid.UUID) -> None:
        return None

    async def case_by_opportunity(self, opportunity_id: str) -> None:
        return None  # a new opportunity: the checks after it are what these tests exercise

    staff: bool = True
    owner: uuid.UUID | None = None

    async def may_own_case(self, user_uid: uuid.UUID, case_uid: uuid.UUID) -> bool:
        return self.staff

    async def case_owner(self, case_uid: uuid.UUID) -> uuid.UUID | None:
        return self.owner

    async def set_case_owner(self, case_uid: uuid.UUID, user_uid: uuid.UUID) -> None:
        self.owner = user_uid
        self.written.append("owner")

    in_tenant: bool = True
    kind: tuple[str, bool] | None = ("external", True)  # (user_type, is_primary)
    external_tenant: bool = True

    async def user_in_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
        return self.in_tenant

    async def user_kind(self, user_uid: uuid.UUID) -> tuple[str, bool] | None:
        return self.kind

    async def external_tenant_exists(self, tenant_uid: uuid.UUID) -> bool:
        return self.external_tenant

    async def set_case_primary_user(self, case_uid: uuid.UUID, user_uid: uuid.UUID) -> None:
        self.written.append("primary_user")

    async def customer_type_uid(self, key: str) -> uuid.UUID | None:
        return self.customer_type

    async def current_version_uid(self, ct: uuid.UUID) -> uuid.UUID | None:
        return self.version

    async def case_by_uid(self, uid: uuid.UUID) -> CaseRow | None:
        return CaseRow(CASE, TENANT, "006X", None, "active") if uid == CASE else None

    owner_calls: int = 0
    owner_after_check: uuid.UUID | None = None  # who holds the id once the first check is past

    async def parent_salesforce_id(self, case_uid: uuid.UUID) -> str | None:
        return None  # no parent account yet

    async def external_ref_account(self, system: str, ext: str) -> uuid.UUID | None:
        return None  # held by the onboarding only

    async def external_ref_owner(self, system: str, ext: str) -> uuid.UUID | None:
        self.owner_calls += 1
        if self.owner_calls > 1 and self.owner_after_check is not None:
            return self.owner_after_check
        return self.owners.get(ext)

    async def create_account(self, case: CaseRef, key: str, name: str, parent: Any) -> Any:
        self.written.append(f"account:{key}")
        return uuid.uuid4(), True

    taken_at_insert: bool = False  # another onboarding got the id between the check and the insert

    async def add_external_ref(self, *a: Any, **k: Any) -> bool:
        if self.taken_at_insert:
            return False
        self.written.append("ref")
        return True

    async def data_fields(self, keys: list[str]) -> dict[str, DataField]:
        return {k: v for k, v in self.fields.items() if k in keys}

    async def record_value(self, *a: Any, **k: Any) -> bool:
        self.written.append("value")
        return True

    existing_case: CaseRef | None = None

    async def create_case(self, *a: Any) -> tuple[CaseRef, bool]:
        if self.existing_case is not None:
            return self.existing_case, False
        return CaseRef(CASE, TENANT), True

    async def commit(self) -> None:
        self.committed += 1


def service(repo: FakeRepo) -> CaseService:
    return CaseService(repo)  # type: ignore[arg-type]


async def test_no_published_workflow_for_the_type_is_409() -> None:
    with pytest.raises(ApiError) as exc:
        await service(FakeRepo(version=None)).create_case(TENANT, "006X", "gpo")
    assert (exc.value.status_code, exc.value.code) == (409, "no_workflow")


async def test_an_unknown_customer_type_is_422() -> None:
    with pytest.raises(ApiError) as exc:
        await service(FakeRepo(customer_type=None)).create_case(TENANT, "006X", "zzz")
    assert (exc.value.status_code, exc.value.code) == (422, "unknown_customer_type")


async def test_a_taken_salesforce_id_refuses_before_anything_is_made() -> None:
    repo = FakeRepo(owners={"001TAKEN": uuid.uuid4()})
    accounts = [
        AccountIn(key="parent", name="P", salesforce_id="001OK"),
        AccountIn(key="site_1", name="S", parent="parent", salesforce_id="001TAKEN"),
    ]
    with pytest.raises(ApiError) as exc:
        await service(repo).put_accounts(CASE, accounts, "salesforce")
    assert (exc.value.status_code, exc.value.code) == (409, "salesforce_id_in_use")
    assert repo.written == [] and repo.committed == 0


async def test_the_id_this_case_already_holds_is_not_taken() -> None:
    repo = FakeRepo(owners={"001OK": CASE})
    made, total = await service(repo).put_accounts(
        CASE, [AccountIn(key="parent", name="P", salesforce_id="001OK")], "salesforce"
    )
    assert (made, total) == (1, 1) and repo.committed == 1


async def test_an_invalid_site_value_names_the_site_and_the_key_only() -> None:
    repo = FakeRepo(fields={"dea_number": DataField(uuid.uuid4(), "numeric")})
    accounts = [
        AccountIn(key="parent", name="P"),
        AccountIn(key="site_1", name="S", parent="parent", dea_number="not-a-number"),
    ]
    with pytest.raises(ApiError) as exc:
        await service(repo).put_accounts(CASE, accounts, "salesforce")
    assert exc.value.code == "invalid_site_value"
    assert "site_1" in exc.value.message and "dea_number" in exc.value.message
    assert "not-a-number" not in exc.value.message and repo.committed == 0


async def test_values_with_an_unknown_or_mistyped_key_write_nothing_and_name_keys_only() -> None:
    repo = FakeRepo(fields={"legal_name": DataField(uuid.uuid4(), "boolean")})
    with pytest.raises(ApiError) as exc:
        await service(repo).put_start_values(
            CASE, {"legal_name": "Secret Name", "nope": 1}, "sales", "salesforce"
        )
    assert exc.value.code == "invalid_values"
    assert "Unknown: nope" in exc.value.message and "Wrong type: legal_name" in exc.value.message
    assert "Secret Name" not in exc.value.message and repo.written == []


async def test_only_the_npi_is_recorded_on_the_identifiers_route() -> None:
    with pytest.raises(ApiError) as exc:
        await service(FakeRepo()).put_identifiers(CASE, {"hin": "123"}, "salesforce", "unverified")
    assert (exc.value.status_code, exc.value.code) == (422, "identifier_not_allowed")


async def test_an_unknown_case_is_404_on_every_write() -> None:
    svc = service(FakeRepo())
    other = uuid.uuid4()
    for call in (
        svc.put_start_values(other, {}, "sales", "salesforce"),
        svc.put_identifiers(other, {}, "salesforce", "unverified"),
        svc.put_external_ref(other, "salesforce", "x"),
        svc.init_workflow(other),
        svc.start_workflow(other),
        svc.validate_records(other, [], []),
    ):
        with pytest.raises(ApiError) as exc:
            await call
        assert (exc.value.status_code, exc.value.code) == (404, "case_not_found")


def test_the_account_list_needs_exactly_one_parent_and_unique_keys() -> None:
    with pytest.raises(ValueError, match="exactly one parent"):
        AccountsPut(accounts=[AccountIn(key="a", name="A", parent="b")])
    with pytest.raises(ValueError, match="different"):
        AccountsPut(accounts=[AccountIn(key="a", name="A"), AccountIn(key="a", name="B")])
    with pytest.raises(ValueError, match="parent account"):
        AccountsPut(
            accounts=[
                AccountIn(key="a", name="A"),
                AccountIn(key="b", name="B", parent="a"),
                AccountIn(key="c", name="C", parent="b"),
            ]
        )


def test_an_identifier_of_an_unknown_type_is_refused_by_the_schema() -> None:
    with pytest.raises(ValueError, match="known type"):
        IdentifiersPut(identifiers={"passport": "1"})


def test_a_number_that_is_not_finite_does_not_fit_a_numeric_field() -> None:
    from app.repository import coerce

    assert coerce("numeric", float("nan")) is None
    assert coerce("numeric", float("inf")) is None
    assert coerce("numeric", float("-inf")) is None
    assert coerce("numeric", 12.5) is not None


def test_only_the_tenant_and_user_foreign_keys_are_mapped_to_a_refusal() -> None:
    from sqlalchemy.exc import IntegrityError

    from app.errors import map_integrity_error

    class Driver(Exception):
        def __init__(self, constraint_name: str) -> None:
            super().__init__("x")
            self.constraint_name = constraint_name

    def error(name: str) -> IntegrityError:
        return IntegrityError("stmt", {}, Driver(name))

    tenant = map_integrity_error(error("onboarding_case_tenant_uid_fk"))
    assert (tenant.status_code, tenant.code) == (422, "tenant_not_found")
    user = map_integrity_error(error("onboarding_case_primary_user_uid_fkey"))
    assert (user.status_code, user.code) == (422, "user_not_found")
    other = map_integrity_error(error("onboarding_case_customer_type_uid_fk"))
    assert (other.status_code, other.code) == (500, "database_error")


async def test_an_id_taken_by_another_onboarding_between_the_check_and_the_insert_is_a_409() -> (
    None
):
    other = uuid.uuid4()
    repo = FakeRepo(taken_at_insert=True, owner_after_check=other)
    with pytest.raises(ApiError) as caught:
        await service(repo).put_accounts(
            CASE, [AccountIn(key="parent", name="P", salesforce_id="001RACE")], "salesforce"
        )
    assert (caught.value.status_code, caught.value.code) == (409, "salesforce_id_in_use")
    assert repo.committed == 0


async def test_an_id_this_onboarding_already_holds_is_not_a_conflict_when_the_insert_skips_it() -> (
    None
):
    repo = FakeRepo(taken_at_insert=True, owner_after_check=CASE)
    made, total = await service(repo).put_accounts(
        CASE, [AccountIn(key="parent", name="P", salesforce_id="001MINE")], "salesforce"
    )
    assert (made, total) == (1, 1)


async def test_an_opportunity_with_a_case_in_another_tenant_is_refused_with_no_ids_and_logged() -> (
    None
):
    from structlog.testing import capture_logs

    other = uuid.uuid4()
    repo = FakeRepo(existing_case=CaseRef(CASE, other))
    with capture_logs() as captured, pytest.raises(ApiError) as exc:
        await service(repo).create_case(TENANT, "006X", "gpo")
    assert (exc.value.status_code, exc.value.code) == (409, "opportunity_in_other_tenant")
    assert str(other) not in exc.value.message and str(CASE) not in exc.value.message
    assert repo.committed == 0
    warned = [e for e in captured if e["event"] == "opportunity_in_other_tenant"]
    assert warned and warned[0]["log_level"] == "warning"
    assert warned[0]["requested_tenant_uid"] == TENANT


async def test_a_tenant_that_is_not_an_external_one_is_refused_before_anything_is_made() -> None:
    repo = FakeRepo(external_tenant=False)
    with pytest.raises(ApiError) as exc:
        await service(repo).create_case(TENANT, "006X", "gpo")
    assert (exc.value.status_code, exc.value.code) == (422, "tenant_not_found")
    assert repo.committed == 0


async def test_the_primary_user_must_be_an_external_primary_member_of_the_tenant() -> None:
    ok = FakeRepo()
    await service(ok).set_primary_user(CASE, uuid.uuid4())
    assert ok.written == ["primary_user"] and ok.committed == 1
    for repo, code in (
        (FakeRepo(in_tenant=False), "user_not_in_tenant"),
        (FakeRepo(kind=("internal", True)), "user_not_external"),
        (FakeRepo(kind=("external", False)), "user_not_primary"),
    ):
        with pytest.raises(ApiError) as exc:
            await service(repo).set_primary_user(CASE, uuid.uuid4())
        assert (exc.value.status_code, exc.value.code) == (422, code)
        assert repo.written == [] and repo.committed == 0


def test_the_values_and_the_address_have_a_size_limit() -> None:
    from app.schemas import StartValuesPut

    with pytest.raises(ValueError, match="too large"):
        StartValuesPut(values={"legal_name": "x" * 70000})
    with pytest.raises(ValueError, match="too large"):
        AccountIn(key="a", name="A", address={"line1": "x" * 5000})
    with pytest.raises(ValueError):
        AccountIn(key="a", name="A", address={f"k{i}": "v" for i in range(21)})
    assert StartValuesPut(values={"legal_name": "x" * 1000}).values
    assert AccountIn(key="a", name="A", address={"line1": "1 Main St", "zip": "45402"}).address


async def test_the_case_is_given_to_the_specialist_and_the_first_owner_has_no_previous() -> None:
    repo, user = FakeRepo(), uuid.uuid4()
    assert await service(repo).set_owner(CASE, user) is None
    assert repo.owner == user and repo.written == ["owner"] and repo.committed == 1


async def test_a_later_assignment_replaces_the_owner_and_returns_the_earlier_one() -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    repo = FakeRepo(owner=first)
    assert await service(repo).set_owner(CASE, second) == first
    assert repo.owner == second


async def test_the_same_owner_again_writes_nothing() -> None:
    user = uuid.uuid4()
    repo = FakeRepo(owner=user)
    assert await service(repo).set_owner(CASE, user) == user
    assert repo.written == []


async def test_a_user_who_may_not_own_the_case_is_refused_and_nothing_is_written() -> None:
    repo = FakeRepo(staff=False)
    with pytest.raises(ApiError) as exc:
        await service(repo).set_owner(CASE, uuid.uuid4())
    assert (exc.value.status_code, exc.value.code) == (422, "owner_not_allowed")
    assert repo.written == [] and repo.committed == 0


async def test_an_unknown_case_is_404_for_the_owner_too() -> None:
    with pytest.raises(ApiError) as exc:
        await service(FakeRepo()).set_owner(uuid.uuid4(), uuid.uuid4())
    assert (exc.value.status_code, exc.value.code) == (404, "case_not_found")


async def test_the_owner_assignment_is_logged_with_ids_only() -> None:
    from structlog.testing import capture_logs

    user = uuid.uuid4()
    with capture_logs() as captured:
        await service(FakeRepo()).set_owner(CASE, user)
    [line] = [e for e in captured if e["event"] == "case_owner_assigned"]
    assert line["owner_user_uid"] == user and line["changed"] is True and "duration_ms" in line
