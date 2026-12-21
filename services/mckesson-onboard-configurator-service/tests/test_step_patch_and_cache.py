"""The step patch accepts only the shapes the snapshot reads, and a version's status is never kept
past its next change (no database: the catalogue repository is replaced)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.db import get_session
from app.main import create_app
from app.routes.configurator import DocumentNeed, StepPatch

RUNNER_KEY = "r" * 24
VERSION = uuid.uuid4()


# --- StepPatch ---------------------------------------------------------------------------------


def test_documents_name_a_type_or_a_rule_never_both_never_neither() -> None:
    patch = StepPatch(documents=[{"type": "w_9"}, {"from_rule": "required_documents"}])
    assert [d.model_dump(exclude_none=True) for d in patch.documents or []] == [
        {"type": "w_9"},
        {"from_rule": "required_documents"},
    ]
    for bad in ({}, {"type": "w_9", "from_rule": "r"}, {"type": "W 9"}, {"other": "x"}):
        with pytest.raises(ValidationError):
            DocumentNeed(**bad)
    with pytest.raises(ValidationError):
        StepPatch(documents=[{"type": "w_9", "anything": "else"}])


def test_a_document_key_is_bounded() -> None:
    with pytest.raises(ValidationError):
        DocumentNeed(type="a" * 61)


def test_who_items_are_audience_words() -> None:
    assert StepPatch(who=["customer", "internal"]).who == ["customer", "internal"]
    for bad in ([], [""], ["Customer"], ["a b"], ["x" * 61], ["a"] * 21, ["1st"]):
        with pytest.raises(ValidationError):
            StepPatch(who=bad)


# --- cache headers of a version's status ---------------------------------------------------------


class FakeCatalog:
    rows: list[dict[str, Any]] = []

    def __init__(self, session: Any) -> None:
        pass

    async def versions(self, uids: Any) -> list[dict[str, Any]]:
        return self.rows


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr("app.routes.catalog.CatalogRepository", FakeCatalog)
    app = create_app(
        Settings(
            database_url="postgresql://x@localhost:1/none",
            service_tokens={"bff-internal": "b" * 24, "workflow-runner": RUNNER_KEY},
        ),
        identity=None,
    )

    async def no_database() -> Any:
        yield object()

    app.dependency_overrides[get_session] = no_database
    return TestClient(app, raise_server_exceptions=False)


def row(status: str) -> dict[str, Any]:
    return {"version_uid": str(VERSION), "status": status, "version_no": 2}


@pytest.mark.parametrize("status", ["draft", "in_review", "approved"])
def test_a_version_that_can_still_change_status_is_asked_for_again(
    client: TestClient, status: str
) -> None:
    FakeCatalog.rows = [row(status)]
    headers = {"x-service-token": RUNNER_KEY}
    one = client.get(f"/workflow-versions/{VERSION}", headers=headers)
    many = client.get("/workflow-versions", params={"uids": str(VERSION)}, headers=headers)
    for got in (one, many):
        assert got.status_code == 200, got.text
        assert "max-age=0" in got.headers["cache-control"]
        assert "no-cache" in got.headers["cache-control"]


def test_a_published_version_keeps_the_short_cache(client: TestClient) -> None:
    FakeCatalog.rows = [row("published")]
    headers = {"x-service-token": RUNNER_KEY}
    one = client.get(f"/workflow-versions/{VERSION}", headers=headers)
    many = client.get("/workflow-versions", params={"uids": str(VERSION)}, headers=headers)
    for got in (one, many):
        assert got.status_code == 200, got.text
        assert "max-age=60" in got.headers["cache-control"]


def test_one_unsettled_version_in_a_batch_makes_the_batch_uncached(client: TestClient) -> None:
    FakeCatalog.rows = [row("published"), row("approved")]
    got = client.get(
        "/workflow-versions",
        params={"uids": str(VERSION)},
        headers={"x-service-token": RUNNER_KEY},
    )
    assert "max-age=0" in got.headers["cache-control"]
