"""Against the REAL NPI Registry (network). Excluded from the default run:

    poetry run pytest -m live -v

The registry is public and needs no credentials, but it is a third party: these tests can fail when
it is slow, down, or when a provider's record changes. They check the shape, not the people.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from thirdparty_client import LocalFileSink, ThirdPartyExecutor, ThirdPartyService

pytestmark = pytest.mark.live


async def test_a_known_npi_is_found_and_archived(tmp_path: Path) -> None:
    executor = ThirdPartyExecutor(sink=LocalFileSink(tmp_path))
    try:
        result = await executor.execute(ThirdPartyService.NPI_LOOKUP, {"npi": "1467949560"})
    finally:
        await executor.aclose()

    assert result.status_code == 200
    data = json.loads(result.body)
    assert data["result_count"] == 1
    assert data["results"][0]["number"] == "1467949560"
    assert data["results"][0]["enumeration_type"] == "NPI-1"
    [stored] = list(tmp_path.rglob(f"*-{result.response_id}.json"))
    archived = json.loads(stored.read_text(encoding="utf-8"))
    assert archived["response"]["body"] == data  # taxonomy codes and all, nothing masked


async def test_a_valid_but_unassigned_npi_returns_no_results() -> None:
    executor = ThirdPartyExecutor()
    try:
        result = await executor.execute(ThirdPartyService.NPI_LOOKUP, {"npi": "1234567893"})
    finally:
        await executor.aclose()
    assert result.status_code == 200
    assert json.loads(result.body)["result_count"] == 0


async def test_the_sample_search_returns_three_ohio_individuals() -> None:
    executor = ThirdPartyExecutor()
    try:
        result = await executor.execute(
            ThirdPartyService.NPI_SEARCH,
            {"last_name": "Smith", "state": "OH", "enumeration_type": "NPI-1", "limit": 3},
        )
    finally:
        await executor.aclose()
    data = json.loads(result.body)
    assert result.status_code == 200
    assert data["result_count"] == 3
    assert all(item["enumeration_type"] == "NPI-1" for item in data["results"])
