"""RUN-2: inside the tenant scope the caller's roles still decide who may upload to a case
(app.visibility): a case the caller may not see answers the same 404 as a case that is not there."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.errors import ApiError
from app.routes import documents

CASE = SimpleNamespace(uid=uuid.uuid4())
OWNER = uuid.uuid4()


class _Intake:
    def __init__(self, session: Any) -> None: ...

    async def case_by_uid(self, uid: uuid.UUID) -> Any:
        return CASE

    async def owning_tenant_uid(self, uid: uuid.UUID) -> uuid.UUID:
        return OWNER


class _Scope:
    def allows(self, tenant: uuid.UUID) -> bool:
        return tenant == OWNER


def _body() -> Any:
    return SimpleNamespace(onboarding_id=CASE.uid, document_type="w9", file_name="w9.pdf")


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> None:
    async def viewer(session: Any, person: Any, scope: Any) -> str:
        return "viewer"

    monkeypatch.setattr(documents, "IntakeRepository", _Intake)
    monkeypatch.setattr(documents, "build_viewer", viewer)


async def test_a_case_the_viewer_may_not_see_is_a_404_before_anything_is_stored(
    wired: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def not_visible(session: Any, case_uid: Any, viewer: Any) -> bool:
        return False

    async def must_not_run(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("nothing may be looked up or stored for a case the caller cannot see")

    monkeypatch.setattr(documents, "case_visible", not_visible)
    monkeypatch.setattr(documents, "DocumentRepository", must_not_run)
    monkeypatch.setattr(documents, "accept_event", must_not_run)
    with pytest.raises(ApiError) as caught:
        await documents.upload(
            _body(), SimpleNamespace(), SimpleNamespace(), _Scope(), SimpleNamespace(name="x")
        )
    assert caught.value.status_code == 404
    assert caught.value.code == "onboarding_not_found"
