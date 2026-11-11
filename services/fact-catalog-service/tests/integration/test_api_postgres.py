"""HTTP API end to end against real PostgreSQL (schema from Alembic, data from the seed)."""

from __future__ import annotations

from typing import Any

import pytest
from app import __version__
from app.db.models import FactKind, FactType
from app.seed import DEFAULT_FILE, load_definitions, main
from fastapi.testclient import TestClient

from tests.sample_rules import SAMPLE_RULES

SEEDED = len(load_definitions(DEFAULT_FILE))


@pytest.fixture
def seeded(client: TestClient) -> TestClient:
    assert main([]) == 0  # DATABASE_URL was set by the migrated_database fixture
    return client


def new_fact(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "new_fact",
        "label": "New fact",
        "kind": "fact",
        "type": "number",
        "category": "account",
        "description": "A new fact.",
    }
    body.update(overrides)
    return body


def test_health_ok_when_database_reachable(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__, "database": "ok"}


def test_list_returns_the_seeded_catalog_with_every_documented_field(seeded: TestClient) -> None:
    body = seeded.get("/facts").json()
    assert body["count"] == SEEDED == len(body["facts"])
    for fact in body["facts"]:
        assert set(fact) == {
            "id", "name", "label", "aliases", "kind", "type", "category", "description",
            "example", "allowed_values", "collected_at_intake", "downstream_systems",
            "source", "created_at", "updated_at",
        }  # fmt: skip
        assert fact["source"] == "seed" and fact["description"] and fact["label"]
    keys = [(f["category"], f["name"]) for f in body["facts"]]
    assert keys == sorted(keys)  # ordered by category, then name


def test_kind_filter_treats_both_as_input_and_output(seeded: TestClient) -> None:
    def names(**params: str) -> set[str]:
        response = seeded.get("/facts", params=params)
        assert response.status_code == 200
        return {f["name"] for f in response.json()["facts"]}

    facts, outcomes, both = names(kind="fact"), names(kind="outcome"), names(kind="both")
    assert "est_drug_spend" in facts and "est_drug_spend" not in outcomes
    assert "mdm_queue" in outcomes and "mdm_queue" not in facts
    assert {"account_request_type", "enhanced_docs_required"} == both
    assert both <= facts and both <= outcomes
    assert facts | outcomes == names()


def test_category_filter_and_validation(seeded: TestClient) -> None:
    credit = seeded.get("/facts", params={"category": "credit"}).json()
    assert {f["category"] for f in credit["facts"]} == {"credit"} and credit["count"] == 5
    assert seeded.get("/facts", params={"category": "nope"}).json() == {"facts": [], "count": 0}
    assert seeded.get("/facts", params={"kind": "bogus"}).status_code == 422


def test_by_category_groups_everything_and_is_not_captured_as_a_name(seeded: TestClient) -> None:
    response = seeded.get("/facts/by-category")
    assert response.status_code == 200
    groups = response.json()["categories"]
    assert [g["category"] for g in groups] == sorted(g["category"] for g in groups)
    assert sum(len(g["facts"]) for g in groups) == SEEDED
    for group in groups:
        assert {f["category"] for f in group["facts"]} == {group["category"]}


def test_get_one_fact_returns_type_values_example_and_related(seeded: TestClient) -> None:
    spend = seeded.get("/facts/est_drug_spend").json()
    assert (spend["kind"], spend["type"], spend["category"]) == ("fact", "money", "customer")
    assert spend["label"] == "Estimated drug spend" and "drug spend" in spend["aliases"]
    assert spend["allowed_values"] is None and spend["example"] and spend["related"] == []
    assert spend["collected_at_intake"] is True and spend["downstream_systems"] == []

    specialty = seeded.get("/facts/specialty").json()
    assert specialty["type"] == "choice" and len(specialty["allowed_values"]) == 11
    assert "family medicine" in specialty["allowed_values"]

    count = seeded.get("/facts/customer_group_count").json()
    assert count["related"] == [{"name": "customer_group", "relationship_type": "derived_from"}]
    assert count["collected_at_intake"] is False

    assert seeded.get("/facts/not_a_fact").status_code == 404
    assert seeded.get("/facts/Not-A-Fact").status_code == 404


# ----------------------------------------------------------------- GET /catalog


def test_catalog_splits_facts_and_outcomes_in_the_shape_the_mcp_tool_reads(
    seeded: TestClient,
) -> None:
    response = seeded.get("/catalog")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"facts", "outcomes"}
    fact_names = {e["name"] for e in body["facts"]}
    outcome_names = {e["name"] for e in body["outcomes"]}
    # An entry of kind "both" is listed in both, so each list is complete for its use.
    assert {"account_request_type", "enhanced_docs_required"} <= fact_names & outcome_names
    assert fact_names | outcome_names == {f["name"] for f in seeded.get("/facts").json()["facts"]}
    assert "est_drug_spend" in fact_names and "est_drug_spend" not in outcome_names
    assert "mdm_queue" in outcome_names and "mdm_queue" not in fact_names
    # Every key the MCP tool's search reads (name, label, aliases, description) is present.
    for entry in body["facts"] + body["outcomes"]:
        assert {"name", "label", "aliases", "description", "type", "allowed_values"} <= set(entry)


class CatalogFromApi:
    """The validators' `FactCatalog` protocol over GET /catalog.

    services/onboard-rules validators/context.py defines five methods (has_fact, has_outcome,
    label, check_value, collected) and says "anything with these methods fits"; this is how
    the real service plugs in. `check_value` here is deliberately minimal (closed lists only):
    it shows the entry carries enough (`type`, `allowed_values`) for the editor's own value
    conversion, which works because the type vocabulary is identical.
    """

    def __init__(self, payload: dict[str, Any]) -> None:
        self._facts = {e["name"]: e for e in payload["facts"]}
        self._outcomes = {e["name"]: e for e in payload["outcomes"]}

    def has_fact(self, name: str) -> bool:
        return name in self._facts

    def has_outcome(self, name: str) -> bool:
        return name in self._outcomes

    def label(self, name: str) -> str | None:
        entry = self._facts.get(name) or self._outcomes.get(name)
        return entry["label"] if entry else None

    def collected(self, name: str) -> bool | None:
        entry = self._facts.get(name)  # only facts are collected; None for anything else
        return bool(entry["collected_at_intake"]) if entry else None

    def check_value(self, name: str, text: str) -> str | None:
        entry = self._facts.get(name) or self._outcomes.get(name)
        if entry is None or entry["type"] not in ("choice", "choices"):
            return None
        parts = (
            [p.strip() for p in text.split(",")] if entry["type"] == "choices" else [text.strip()]
        )
        bad = [p for p in parts if p and p not in entry["allowed_values"]]
        return (
            f"{', '.join(bad)} is not one of: {', '.join(entry['allowed_values'])}" if bad else None
        )


def test_catalog_answers_the_validators_for_every_name_the_sample_rules_use(
    seeded: TestClient,
) -> None:
    catalog = CatalogFromApi(seeded.get("/catalog").json())
    for rule_id, (uses, produces) in SAMPLE_RULES.items():
        for name in uses:
            assert catalog.has_fact(name), (rule_id, name)
            assert catalog.label(name), (rule_id, name)
        for name in produces:
            assert catalog.has_outcome(name), (rule_id, name)
            assert catalog.label(name), (rule_id, name)
    assert not catalog.has_fact("nope") and not catalog.has_outcome("nope")
    assert not catalog.has_fact("mdm_queue")  # an outcome is not a fact
    assert catalog.label("nope") is None
    assert catalog.label("mdm_queue") == "Master data queue"

    # collected(): the intake flag for facts, None for outcomes and unknown names.
    assert catalog.collected("est_drug_spend") is True
    assert catalog.collected("parent_account_number") is False
    assert catalog.collected("mdm_queue") is None and catalog.collected("nope") is None

    # check_value(): the type and allowed values are enough to judge an example value.
    assert catalog.check_value("specialty", "oncology") is None
    assert "astrology" in (catalog.check_value("specialty", "astrology") or "")
    assert catalog.check_value("designations", "MID, 340B") is None
    assert catalog.check_value("designations", "MID, bogus") is not None
    assert catalog.check_value("est_drug_spend", "anything") is None  # not a closed list


# ------------------------------------------------------------------- POST /facts


def test_post_adds_an_admin_fact_that_is_then_readable_everywhere(seeded: TestClient) -> None:
    created = seeded.post(
        "/facts",
        json=new_fact(
            name="shipping_zone",
            label="Shipping zone",
            aliases=["zone"],
            type="choice",
            allowed_values=["a", "b"],
            collected_at_intake=False,
            downstream_systems=["CRM"],
        ),
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["source"] == "admin" and body["allowed_values"] == ["a", "b"]
    assert body["aliases"] == ["zone"] and body["downstream_systems"] == ["CRM"]
    assert body["collected_at_intake"] is False
    assert seeded.get("/facts/shipping_zone").json()["id"] == body["id"]
    assert seeded.get("/facts").json()["count"] == SEEDED + 1
    assert "shipping_zone" in {e["name"] for e in seeded.get("/catalog").json()["facts"]}


def test_post_never_overwrites_and_a_conflict_does_not_poison_later_requests(
    seeded: TestClient,
) -> None:
    assert seeded.post("/facts", json=new_fact(name="dup_fact", label="Dup")).status_code == 201
    again = seeded.post(
        "/facts", json=new_fact(name="dup_fact", label="Other", description="changed")
    )
    assert again.status_code == 409 and "name 'dup_fact'" in again.json()["detail"]
    assert seeded.get("/facts/dup_fact").json()["description"] == "A new fact."
    # A seeded name is protected the same way.
    clash = seeded.post("/facts", json=new_fact(name="est_drug_spend", label="Mine"))
    assert clash.status_code == 409
    # The failed transaction was rolled back; the next request works.
    assert seeded.post("/facts", json=new_fact(name="other_fact", label="Fine")).status_code == 201


def test_post_rejects_a_label_already_used_ignoring_case(seeded: TestClient) -> None:
    # Labels match example-table columns to facts, so they must be unambiguous.
    clash = seeded.post("/facts", json=new_fact(name="another_spend", label="ESTIMATED drug SPEND"))
    assert clash.status_code == 409
    assert "label" in clash.json()["detail"] and "ESTIMATED drug SPEND" in clash.json()["detail"]
    assert seeded.get("/facts/another_spend").status_code == 404
    assert seeded.post("/facts", json=new_fact(name="ok_fact", label="Unique")).status_code == 201


@pytest.mark.parametrize(
    "overrides",
    [
        {"name": "Bad-Name"},
        {"kind": "bogus"},
        {"type": "bogus"},
        {"type": "currency"},  # not in the editor's vocabulary
        {"type": "choice"},  # choice without allowed values
        {"type": "number", "allowed_values": ["a"]},  # values on a non-choice type
        {"label": ""},
        {"aliases": ["Dup", "dup"]},
        {"aliases": ["New fact"]},  # same as the label
        {"description": ""},
        {"source": "seed"},  # source is set by the service
        {"unexpected": 1},
    ],
)
def test_post_validation_errors_are_422(client: TestClient, overrides: dict[str, Any]) -> None:
    assert client.post("/facts", json=new_fact(**overrides)).status_code == 422


def test_post_without_a_label_is_422(client: TestClient) -> None:
    body = new_fact()
    del body["label"]
    assert client.post("/facts", json=body).status_code == 422


def test_read_only_contract_has_no_update_or_delete_routes(seeded: TestClient) -> None:
    for method in ("put", "patch", "delete"):
        response = seeded.request(method, "/facts/est_drug_spend")
        assert response.status_code == 405, method
    assert seeded.post("/facts/est_drug_spend", json=new_fact()).status_code == 405
    assert seeded.delete("/facts").status_code == 405
    assert seeded.post("/catalog", json={}).status_code == 405
    assert seeded.put("/catalog", json={}).status_code == 405
    assert seeded.get("/facts/est_drug_spend").status_code == 200  # untouched


def test_every_api_kind_and_type_is_accepted_by_the_database(client: TestClient) -> None:
    # `alembic check` does not compare CHECK constraints. If a value is added to
    # FactKind / FactType without a migration, the API would accept it and
    # Postgres would reject it (500). This catches that drift.
    for index, kind in enumerate(FactKind):
        response = client.post(
            "/facts", json=new_fact(name=f"kind_{index}", label=f"Kind {index}", kind=kind.value)
        )
        assert response.status_code == 201, (kind, response.text)
    for index, type_ in enumerate(FactType):
        extra = {"allowed_values": ["x"]} if type_.value in ("choice", "choices") else {}
        response = client.post(
            "/facts",
            json=new_fact(name=f"type_{index}", label=f"Type {index}", type=type_.value, **extra),
        )
        assert response.status_code == 201, (type_, response.text)
