"""The text of a pinned definition is searched once for each snapshot, not on every evaluation."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app import config_client
from app.config_client import ConfigUnavailable, Snapshot
from app.repository import view
from app.repository.view import TENANT_NAME, ViewRepository


class Session:
    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(scalar_one_or_none=lambda: uuid.uuid4())


class Catalog:
    def __init__(self, snapshots: dict[str, dict[str, Any]]) -> None:
        self.snapshots = snapshots
        self.asked = 0

    async def snapshot(self, version: uuid.UUID) -> Snapshot | None:
        self.asked += 1
        if not self.snapshots:
            return None
        sha, body = next(iter(self.snapshots.items()))
        return Snapshot(version, "published", sha, True, body)


@pytest.fixture(autouse=True)
def _fresh() -> Any:
    view._NAMED.clear()
    yield
    config_client.use(None)
    view._NAMED.clear()


async def test_the_search_runs_once_for_each_snapshot_and_word(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    catalog = Catalog({"sha-1": {"tasks": [{"context": {"Customer": "{tenant_name}"}}]}})
    config_client.use(catalog)  # type: ignore[arg-type]
    searches = 0
    real_dumps = json.dumps

    def counting(*args: Any, **kwargs: Any) -> str:
        nonlocal searches
        searches += 1
        return real_dumps(*args, **kwargs)

    monkeypatch.setattr(view.json, "dumps", counting)
    repo = ViewRepository(Session())  # type: ignore[arg-type]
    case = uuid.uuid4()
    assert await repo._snapshot_names(TENANT_NAME, case) is True
    assert await repo._snapshot_names(TENANT_NAME, case) is True
    assert await repo._snapshot_names("something_else", case) is False
    assert searches == 2, "one for tenant_name, one for the other word: not one for each call"


async def test_another_snapshot_is_searched_on_its_own() -> None:
    config_client.use(Catalog({"sha-2": {"tasks": []}}))  # type: ignore[arg-type]
    repo = ViewRepository(Session())  # type: ignore[arg-type]
    assert await repo._snapshot_names(TENANT_NAME, uuid.uuid4()) is False
    config_client.use(Catalog({"sha-3": {"x": "tenant_name"}}))  # type: ignore[arg-type]
    assert await repo._snapshot_names(TENANT_NAME, uuid.uuid4()) is True


async def test_a_case_with_no_snapshot_is_an_error_not_a_no() -> None:
    config_client.use(Catalog({}))  # type: ignore[arg-type]
    with pytest.raises(ConfigUnavailable):
        await ViewRepository(Session())._snapshot_names(TENANT_NAME, uuid.uuid4())  # type: ignore[arg-type]
