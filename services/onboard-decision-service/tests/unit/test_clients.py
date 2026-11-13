"""Version selection and the read-only upstream clients (HTTP faked with httpx.MockTransport)."""

from __future__ import annotations

from datetime import date

import httpx
import pytest
from app.clients.catalog import CatalogClient
from app.clients.rules import RulesClient, RuleVersion, select_version
from app.config import Settings
from app.errors import NoEffectiveVersion, RuleNotFound, UnknownFacts, UpstreamUnavailable

V = [
    RuleVersion("r", 1, date(2026, 1, 1), "a"),
    RuleVersion("r", 2, date(2026, 6, 1), "b"),
    RuleVersion("r", 3, date(2027, 1, 1), "c"),
]


def settings() -> Settings:
    return Settings(
        _env_file=None, database_url="postgresql://x:y@localhost/z", log_format="pretty"
    )


def test_select_version_by_as_of_date() -> None:
    assert select_version("r", V, date(2026, 3, 1)).version_num == 1
    assert select_version("r", V, date(2026, 6, 1)).version_num == 2  # effective date is inclusive
    assert select_version("r", V, date(2030, 1, 1)).version_num == 3


def test_select_version_before_any_is_effective() -> None:
    with pytest.raises(NoEffectiveVersion):
        select_version("r", V, date(2025, 12, 31))


def make_http(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=handler)


async def test_rules_client_reads_versions_with_actor_header() -> None:
    seen: dict[str, str] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["path"], seen["actor"] = req.url.path, req.headers["x-actor"]
        return httpx.Response(
            200,
            json=[
                {"version_num": 2, "effective_date": "2026-06-01", "content": "b"},
                {"version_num": 1, "effective_date": "2026-01-01", "content": "a"},
            ],
        )

    client = RulesClient(settings(), make_http(httpx.MockTransport(handler)))
    versions = await client.approved_versions("r")
    assert [v.version_num for v in versions] == [2, 1]
    assert versions[0].effective_date == date(2026, 6, 1)
    assert seen == {"path": "/rules/r/versions", "actor": "onboard-decision-service"}


async def test_rules_client_maps_404_and_failures() -> None:
    not_found = RulesClient(
        settings(), make_http(httpx.MockTransport(lambda r: httpx.Response(404)))
    )
    with pytest.raises(RuleNotFound):
        await not_found.approved_versions("nope")

    broken = RulesClient(settings(), make_http(httpx.MockTransport(lambda r: httpx.Response(500))))
    with pytest.raises(UpstreamUnavailable):
        await broken.approved_versions("r")

    def refuse(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    down = RulesClient(settings(), make_http(httpx.MockTransport(refuse)))
    with pytest.raises(UpstreamUnavailable) as err:
        await down.approved_versions("r")
    assert "refused" not in err.value.message  # driver text never reaches the caller


CATALOG = {"facts": [{"name": "a"}, {"name": "b"}], "outcomes": [{"name": "x"}]}


async def test_catalog_rejects_unknown_facts_and_caches() -> None:
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=CATALOG)

    now = [0.0]
    client = CatalogClient(settings(), make_http(httpx.MockTransport(handler)), lambda: now[0])
    await client.require_known(["a", "b", "x"])  # "x" is an outcome: a rule may read it as input
    with pytest.raises(UnknownFacts) as err:
        await client.require_known(["a", "zzz", "yyy"])
    assert err.value.extra["unknown_facts"] == ["yyy", "zzz"]
    assert calls == 1  # second check came from the cache

    now[0] = 10_000  # past the TTL: refreshed
    await client.require_known(["a"])
    assert calls == 2


async def test_catalog_serves_last_good_copy_when_refresh_fails() -> None:
    state = {"up": True}

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=CATALOG) if state["up"] else httpx.Response(500)

    now = [0.0]
    client = CatalogClient(settings(), make_http(httpx.MockTransport(handler)), lambda: now[0])
    assert await client.fact_names() == {"a", "b", "x"}
    state["up"], now[0] = False, 10_000
    assert await client.fact_names() == {"a", "b", "x"}  # stale, but still answers


async def test_catalog_cold_start_failure_is_unavailable() -> None:
    client = CatalogClient(
        settings(), make_http(httpx.MockTransport(lambda r: httpx.Response(500)))
    )
    with pytest.raises(UpstreamUnavailable):
        await client.fact_names()
