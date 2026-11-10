"""The 14 seed rules and lists (the rule API's sample data), in the shared rule format."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from onboard_rules import models
from onboard_rules.db import Base
from onboard_rules.domain.catalog import load_catalog
from onboard_rules.seed import seed_if_empty
from onboard_rules.service import RuleService
from onboard_rules.validators import CatalogAdapter, ValidationContext, validate
from rule_schema import Rule, parse_rule, write_rule
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .rule_samples import SEED

FILES = sorted(SEED.glob("*/*.md"))
TEXTS = {f.stem: f.read_text(encoding="utf-8") for f in FILES}
RULES: dict[str, Rule] = {r.metadata.id: r for r in map(parse_rule, TEXTS.values())}
CATALOG = CatalogAdapter(load_catalog())

# Warnings each seed gets. No seed has an error. They are what the validators find on the
# sample data: facts OnBoard does not collect at intake, a missing final Otherwise, an examples
# table that does not go on both sides of a threshold, and three independent rules that set
# send_back_reason.
EXPECTED_WARNINGS = {
    "documents-per-archetype": 0,
    "state-address-groups": 0,
    "acceptable-license-types": 1,
    "attestation-request": 0,
    "bank-statement-matches": 2,
    "controlled-substance-limits": 0,
    "credit-application": 1,
    "dba-matches-hibcc": 2,
    "dea-registration": 0,
    "license-address-check": 3,
    "monitored-path": 0,
    "ohio-tddd": 3,
    "required-documents": 0,
    "same-license-holder": 3,
}


def test_there_are_twelve_rules_and_two_lists() -> None:
    kinds = [r.metadata.kind for r in RULES.values()]
    assert len(RULES) == 14 and kinds.count("list") == 2
    assert sorted(TEXTS) == sorted(EXPECTED_WARNINGS)


@pytest.mark.parametrize("stem", sorted(TEXTS))
def test_a_seed_is_in_the_shared_format_and_written_back_exactly(stem: str) -> None:
    assert write_rule(parse_rule(TEXTS[stem])) == TEXTS[stem]


@pytest.mark.parametrize("stem", sorted(TEXTS))
def test_a_seed_has_no_errors_and_the_expected_warnings(stem: str) -> None:
    rules = {k: v for k, v in RULES.items() if k != stem}
    ctx = ValidationContext(CATALOG, rules, {stem: RULES[stem]})
    report = validate(TEXTS[stem], ctx)
    assert report.valid, [i.message for i in report.errors]
    assert len(report.warnings) == EXPECTED_WARNINGS[stem], [i.message for i in report.warnings]


def test_the_read_only_copies_keep_their_source() -> None:
    copies = {k for k, r in RULES.items() if r.metadata.source}
    assert copies == {
        "acceptable-license-types",
        "controlled-substance-limits",
        "license-address-check",
        "ohio-tddd",
        "same-license-holder",
        "state-address-groups",
    }
    assert {r.metadata.source_version for k, r in RULES.items() if k in copies} == {"10/27/2026"}


def test_the_rules_that_read_lists_point_at_lists_that_exist() -> None:
    for rule in RULES.values():
        for list_id in rule.metadata.lists:
            assert RULES[list_id].metadata.kind == "list"


def test_every_seed_step_sets_only_outcomes_in_the_catalog() -> None:
    for rule in RULES.values():
        for name in rule.metadata.produces:
            assert CATALOG.has_outcome(name), (rule.metadata.id, name)


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as s:
        yield s
    engine.dispose()


def test_the_seed_loads_into_an_empty_database_once(session: Session) -> None:
    assert seed_if_empty(session) == 14
    assert seed_if_empty(session) == 0
    rows = session.scalars(select(models.Rule)).all()
    assert len(rows) == 14 and {r.status for r in rows} == {"approved"}
    monitored = session.get(models.Rule, "monitored-path")
    assert monitored is not None
    assert monitored.kind == "decision rule" and monitored.versions[-1].version_num == 1
    assert monitored.description.startswith("Decides whether a case follows the monitored path")


def test_every_stored_seed_passes_the_service_validation(session: Session) -> None:
    seed_if_empty(session)
    service = RuleService(session)
    for row in session.scalars(select(models.Rule)):
        result = service.validate(row.content, row.id)
        assert result.valid, (row.id, [e.message for e in result.errors])


def test_a_rule_in_the_old_plain_english_style_is_rejected_with_a_line(client: TestClient) -> None:
    old_style = TEXTS["monitored-path"].replace(
        "1. If health_system is yes, then set path to Monitored.",
        "1. If the customer is a health system, use the monitored path.",
    )
    body = client.post("/rules/validate", json={"content": old_style}).json()
    assert body["valid"] is False and body["checks_run"] == ["syntax"]
    (error,) = body["errors"]
    assert error["category"] == "syntax" and error["section"] == "Rule"
    assert error["message"].startswith("line 18: ") and "needs ', then'" in error["message"]


def test_a_list_can_be_saved_through_the_api(client: TestClient) -> None:
    created = client.post(
        "/rules",
        json={"content": TEXTS["documents-per-archetype"]},
        headers={"X-Actor": "alex", "X-Actor-Role": "author"},
    )
    assert created.status_code == 201 or created.status_code == 200, created.text
    assert created.json()["rule"]["kind"] == "list"
    assert created.json()["validation"]["valid"] is True
