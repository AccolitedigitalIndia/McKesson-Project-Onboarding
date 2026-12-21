"""The customer-name check of the start panel and the refusal of a start event with a taken name."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.console.service import customer_name_taken, list_workflows
from app.errors import ApiError
from app.identity import IdentityUnavailable, TenantInfo
from app.repository.view import WorkflowRow
from app.routes import events
from app.routes.events import _refuse_taken_name
from app.schemas import EventIn
from app.tenant_code import tenant_code_for


class _Directory:
    def __init__(self, found: list[TenantInfo]) -> None:
        self._found = found
        self.asked: list[str] = []

    async def tenants_named(self, name: str) -> list[TenantInfo]:
        self.asked.append(name)
        return self._found


def _tenant(code: str = "OPP_2") -> TenantInfo:
    return TenantInfo(uuid.uuid4(), code, "Patel Ophthalmology")


@pytest.mark.asyncio
async def test_a_name_nobody_has_is_free() -> None:
    assert await customer_name_taken("X", _Directory([])) is False  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_a_name_a_customer_has_is_taken() -> None:
    directory = _Directory([_tenant()])
    assert await customer_name_taken("  X ", directory) is True  # type: ignore[arg-type]
    assert directory.asked == ["X"]  # the edge spaces are not asked


@pytest.mark.asyncio
async def test_a_blank_name_is_never_looked_up() -> None:
    directory = _Directory([_tenant()])
    assert await customer_name_taken("   ", directory) is False  # type: ignore[arg-type]
    assert directory.asked == []


def _event(name: str, *, code: str | None = None, account: str | None = None) -> EventIn:
    return EventIn.model_validate(
        {
            "event_type": "salesforce.opportunity.secure_voc",
            "dedupe_key": "k1",
            "subject": {"opportunity_id": "OPP-1"},
            "tenant": {
                "name": name,
                **({"code": code} if code else {}),
                **({"salesforce_account_id": account} if account else {}),
            },
        }
    )


def _repo(found: list[TenantInfo]) -> Any:
    return SimpleNamespace(identity=_Directory(found), session=object())


def _own_tenant(monkeypatch: pytest.MonkeyPatch, uid: uuid.UUID | None) -> None:
    async def tenant_of(self: object, id_type: str, id_value: str) -> uuid.UUID | None:
        return uid

    monkeypatch.setattr(events.TenantIdRepository, "tenant_of", tenant_of)


@pytest.mark.asyncio
async def test_a_start_with_a_taken_name_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _own_tenant(monkeypatch, None)
    with pytest.raises(ApiError) as caught:
        await _refuse_taken_name(_repo([_tenant("OPP_2")]), _event("Patel"))
    assert caught.value.status_code == 409
    assert caught.value.code == "customer_name_taken"


@pytest.mark.asyncio
async def test_a_name_nobody_has_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    _own_tenant(monkeypatch, None)
    await _refuse_taken_name(_repo([]), _event("Patel"))


@pytest.mark.asyncio
async def test_the_tenant_of_the_salesforce_account_is_the_customer_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    own = _tenant("OPP_OWN")
    _own_tenant(monkeypatch, own.uid)
    await _refuse_taken_name(_repo([own]), _event("Patel", account="001ABC"))


@pytest.mark.asyncio
async def test_the_tenant_with_the_derived_code_is_the_customer_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _own_tenant(monkeypatch, None)
    await _refuse_taken_name(_repo([_tenant(tenant_code_for("OPP-1"))]), _event("Patel"))


@pytest.mark.asyncio
async def test_the_event_s_own_code_is_the_customer_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    _own_tenant(monkeypatch, None)
    await _refuse_taken_name(_repo([_tenant("C_PATEL")]), _event("Patel", code="C_PATEL"))


@pytest.mark.asyncio
async def test_another_customer_beside_the_own_one_is_still_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    own = _tenant("OPP_OWN")
    _own_tenant(monkeypatch, own.uid)
    with pytest.raises(ApiError):
        await _refuse_taken_name(_repo([own, _tenant("OPP_2")]), _event("Patel", account="001ABC"))


@pytest.mark.asyncio
async def test_an_event_without_a_tenant_is_not_checked() -> None:
    body = EventIn.model_validate(
        {
            "event_type": "salesforce.opportunity.secure_voc",
            "dedupe_key": "k1",
            "subject": {"opportunity_id": "OPP-1"},
        }
    )
    repo = _repo([_tenant()])
    await _refuse_taken_name(repo, body)
    assert repo.identity.asked == []


@pytest.mark.asyncio
async def test_a_blank_name_asks_nobody() -> None:
    body = _event("   ")
    repo = _repo([_tenant()])
    await _refuse_taken_name(repo, body)
    assert repo.identity.asked == []


def _workflow() -> WorkflowRow:
    return WorkflowRow(
        uid=uuid.uuid4(),
        opportunity_id="OPP-1",
        status="active",
        started_at=datetime(2026, 1, 2, 3, 4, tzinfo=UTC),
        customer_type="gpo",
        workflow_key="wf",
        version_no=1,
        version_status="published",
        tenant_uid=uuid.uuid4(),
        owning_tenant_uid=uuid.uuid4(),
        completed_at=None,
    )


class _Repo:
    def __init__(self, rows: list[WorkflowRow]) -> None:
        self._rows = rows

    async def active_workflows(self, **_: object) -> list[WorkflowRow]:
        return self._rows


class _Names:
    def __init__(self, raises: bool) -> None:
        self._raises = raises

    async def tenants(self, uids: Any) -> dict[uuid.UUID, TenantInfo]:
        if self._raises:
            raise IdentityUnavailable("down")
        return {u: TenantInfo(u, "C_X", "Mother Mary") for u in uids}


@pytest.mark.asyncio
async def test_the_workflow_list_has_the_name_beside_an_unchanged_label() -> None:
    items = await list_workflows(_Repo([_workflow()]), _Names(False), scope=None)  # type: ignore[arg-type]
    assert items[0].customer_name == "Mother Mary"
    assert items[0].label == "OPP-1 (gpo, started 2026-01-02 03:04)"


@pytest.mark.asyncio
async def test_the_workflow_list_still_works_when_the_names_are_unavailable() -> None:
    items = await list_workflows(_Repo([_workflow()]), _Names(True), scope=None)  # type: ignore[arg-type]
    assert items[0].customer_name is None
    assert items[0].label == "OPP-1 (gpo, started 2026-01-02 03:04)"
