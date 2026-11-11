"""Request/response models: the validation rules behind POST /facts and facts.yaml."""

from __future__ import annotations

from typing import Any

import pytest
from app.db.models import FactType
from app.schemas.fact import FactCreate, FactDefinition
from pydantic import ValidationError

# The rule editor's type vocabulary (services/onboard-rules FORMAT.md, `TYPES` in
# onboard_rules/domain/catalog.py). The catalog must use exactly these, so an entry
# means the same thing to the validators, the value conversion and this service.
EDITOR_TYPES = {"yes/no", "number", "money", "text", "date", "choice", "choices", "state"}


def valid(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "est_drug_spend",
        "label": "Estimated drug spend",
        "kind": "fact",
        "type": "money",
        "category": "customer",
        "description": "Estimated annual purchase volume.",
    }
    body.update(overrides)
    return body


def test_type_vocabulary_is_the_rule_editors() -> None:
    assert {t.value for t in FactType} == EDITOR_TYPES


def test_valid_fact_and_defaults() -> None:
    fact = FactCreate.model_validate(valid())
    assert fact.example is None and fact.allowed_values is None
    assert fact.aliases == [] and fact.downstream_systems == []
    assert fact.collected_at_intake is True  # the editor's default too


def test_strips_whitespace() -> None:
    fact = FactCreate.model_validate(valid(description="  padded  ", label=" Spend "))
    assert fact.description == "padded" and fact.label == "Spend"


@pytest.mark.parametrize("type_", ["choice", "choices"])
def test_choice_types_require_allowed_values(type_: str) -> None:
    with pytest.raises(ValidationError, match="allowed_values is required"):
        FactCreate.model_validate(valid(type=type_))
    with pytest.raises(ValidationError, match="allowed_values is required"):
        FactCreate.model_validate(valid(type=type_, allowed_values=[]))
    ok = FactCreate.model_validate(valid(type=type_, allowed_values=["a", "b"]))
    assert ok.allowed_values == ["a", "b"]


@pytest.mark.parametrize("type_", ["yes/no", "number", "money", "text", "date", "state"])
def test_other_types_may_not_carry_allowed_values(type_: str) -> None:
    assert FactCreate.model_validate(valid(type=type_)).allowed_values is None
    with pytest.raises(ValidationError, match="only applies to types choice and choices"):
        FactCreate.model_validate(valid(type=type_, allowed_values=["a"]))


def test_allowed_values_must_be_unique_and_non_empty_strings() -> None:
    with pytest.raises(ValidationError, match="duplicates"):
        FactCreate.model_validate(valid(type="choice", allowed_values=["a", "a"]))
    with pytest.raises(ValidationError):
        FactCreate.model_validate(valid(type="choice", allowed_values=[""]))


@pytest.mark.parametrize("name", ["Bad-Name", "1abc", "with space", "", "UPPER", "a" * 101])
def test_name_must_be_a_rule_token(name: str) -> None:
    with pytest.raises(ValidationError):
        FactCreate.model_validate(valid(name=name))


def test_label_is_required_and_not_blank() -> None:
    body = valid()
    del body["label"]
    with pytest.raises(ValidationError, match="label"):
        FactCreate.model_validate(body)
    for blank in ("", "   "):
        with pytest.raises(ValidationError):
            FactCreate.model_validate(valid(label=blank))
    with pytest.raises(ValidationError):
        FactCreate.model_validate(valid(label="x" * 101))


def test_aliases_must_be_distinct_and_differ_from_the_label() -> None:
    ok = FactCreate.model_validate(valid(aliases=["drug spend", "annual spend"]))
    assert ok.aliases == ["drug spend", "annual spend"]
    with pytest.raises(ValidationError, match="aliases must not contain duplicates"):
        FactCreate.model_validate(valid(aliases=["Drug spend", "drug spend"]))
    with pytest.raises(ValidationError, match="differ from the label"):
        FactCreate.model_validate(valid(aliases=["ESTIMATED DRUG SPEND"]))
    with pytest.raises(ValidationError):
        FactCreate.model_validate(valid(aliases=[""]))


def test_downstream_systems_must_be_distinct() -> None:
    assert FactCreate.model_validate(valid(downstream_systems=["CRM", "Credit"]))
    with pytest.raises(ValidationError, match="downstream_systems"):
        FactCreate.model_validate(valid(downstream_systems=["CRM", "CRM"]))


def test_rejects_unknown_kind_type_and_extra_fields() -> None:
    with pytest.raises(ValidationError):
        FactCreate.model_validate(valid(kind="bogus"))
    with pytest.raises(ValidationError):
        FactCreate.model_validate(valid(type="currency"))  # not in the editor's vocabulary
    with pytest.raises(ValidationError):
        FactCreate.model_validate(valid(source="admin"))  # source is set by the service
    with pytest.raises(ValidationError):
        FactCreate.model_validate(valid(description=""))


def test_definition_accepts_related_links() -> None:
    definition = FactDefinition.model_validate(
        valid(related=[{"name": "customer_group", "relationship_type": "derived_from"}])
    )
    assert definition.related[0].name == "customer_group"
    with pytest.raises(ValidationError):
        FactDefinition.model_validate(valid(related=[{"name": "x", "relationship_type": "bogus"}]))
    # POST /facts does not accept links.
    with pytest.raises(ValidationError):
        FactCreate.model_validate(valid(related=[]))
