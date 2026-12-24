"""Cache headers of the snapshot route and the batch cap, over the real routes (no database: the
repository is replaced)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import get_session
from app.main import create_app
from app.repository.catalog import BATCH_LIMIT

RUNNER_KEY = "r" * 24
VERSION = uuid.uuid4()
SHA = "ab" * 32


def snapshot_row(status: str, hash_matches: bool) -> dict[str, Any]:
    return {
        "version_uid": str(VERSION),
        "status": status,
        "sha256": SHA,
        "hash_matches": hash_matches,
        "snapshot": {"a": 1},
    }


class FakeCatalog:
    row: dict[str, Any] | None = None

    def __init__(self, session: Any) -> None:
        pass

    async def snapshot(self, version_uid: uuid.UUID) -> dict[str, Any] | None:
        return self.row

    async def steps(self, uids: Any) -> list[dict[str, Any]]:
        raise AssertionError("an over-long batch must be refused before the database")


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


def _get(client: TestClient, **headers: str) -> Any:
    return client.get(
        f"/workflow-versions/{VERSION}/snapshot",
        headers={"x-service-token": RUNNER_KEY, **headers},
    )


def test_a_published_snapshot_whose_hash_matches_is_kept_for_good(client: TestClient) -> None:
    FakeCatalog.row = snapshot_row("published", True)
    got = _get(client)
    assert got.status_code == 200
    assert "immutable" in got.headers["cache-control"]
    assert got.headers["etag"] == f'"{SHA}"'
    assert _get(client, **{"if-none-match": f'"x", W/"{SHA}"'}).status_code == 304
    assert _get(client, **{"if-none-match": "*"}).status_code == 304


def test_a_published_snapshot_whose_hash_does_not_match_is_never_kept(client: TestClient) -> None:
    FakeCatalog.row = snapshot_row("published", False)
    got = _get(client)
    assert got.status_code == 200
    control = got.headers["cache-control"]
    assert "immutable" not in control and "max-age=0" in control and "no-cache" in control
    assert got.headers["etag"] != f'"{SHA}"'  # the stored hash is not vouched for


def test_a_retired_snapshot_whose_hash_matches_is_kept_for_good(client: TestClient) -> None:
    # cases started on a version keep reading its snapshot after a later release retires it
    FakeCatalog.row = snapshot_row("retired", True)
    got = _get(client)
    assert "immutable" in got.headers["cache-control"]
    assert got.headers["etag"] == f'"{SHA}"'


def test_a_retired_snapshot_whose_hash_does_not_match_is_never_kept(client: TestClient) -> None:
    FakeCatalog.row = snapshot_row("retired", False)
    control = _get(client).headers["cache-control"]
    assert "immutable" not in control and "max-age=0" in control


def test_a_draft_snapshot_is_not_kept(client: TestClient) -> None:
    FakeCatalog.row = snapshot_row("approved", True)
    control = _get(client).headers["cache-control"]
    assert "immutable" not in control and "max-age=0" in control


def test_a_batch_over_the_cap_is_a_422(client: TestClient) -> None:
    ids = ",".join(str(uuid.uuid4()) for _ in range(BATCH_LIMIT + 1))
    got = client.get(
        "/workflow-steps", params={"uids": ids}, headers={"x-service-token": RUNNER_KEY}
    )
    assert got.status_code == 422
    assert got.json()["error"]["code"] == "too_many_ids"
