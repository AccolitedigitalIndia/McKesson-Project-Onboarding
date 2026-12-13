"""GET /requirements/config?archetype=... — archetype-filtered requirements
with preselected items ordered per the archetype's default_requirements."""

from __future__ import annotations

import pytest
from app.data.fixtures import load_archetypes
from app.main import app
from fastapi.testclient import TestClient
from shared_api.schemas import ArchetypeEnum


@pytest.mark.parametrize(
    "archetype",
    [a.value for a in ArchetypeEnum],
)
def test_requirements_config_returns_nonempty_filtered_list(
    archetype: str, mock_jwt_headers: dict[str, str]
) -> None:
    with TestClient(app) as client:
        r = client.get(
            "/requirements/config",
            params={"archetype": archetype},
            headers=mock_jwt_headers,
        )
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list) and len(body) > 0
    for item in body:
        assert archetype in item["appliesToArchetypes"]


def test_preselected_items_come_first_in_archetype_default_order(
    mock_jwt_headers: dict[str, str],
) -> None:
    archetype = ArchetypeEnum.independent_pharmacy
    default_sequence = next(a.default_requirements for a in load_archetypes() if a.id == archetype)
    with TestClient(app) as client:
        r = client.get(
            "/requirements/config",
            params={"archetype": archetype.value},
            headers=mock_jwt_headers,
        )
    assert r.status_code == 200
    ids = [item["id"] for item in r.json()]
    # Every item in default_sequence that also applies to this archetype must
    # appear at the head of `ids` in declared order.
    preselected_present = [item_id for item_id in default_sequence if item_id in ids]
    assert ids[: len(preselected_present)] == preselected_present


def test_invalid_archetype_returns_422(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get(
            "/requirements/config",
            params={"archetype": "not-a-real-archetype"},
            headers=mock_jwt_headers,
        )
    assert r.status_code == 422


def test_requirements_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.get(
            "/requirements/config",
            params={"archetype": "independent_pharmacy"},
        )
    assert r.status_code == 401
