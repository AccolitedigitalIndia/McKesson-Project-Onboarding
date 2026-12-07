from __future__ import annotations

import pytest
from app.db.models import Item
from app.schemas.item import ItemCreate, ItemStatus, ItemUpdate
from pydantic import ValidationError
from sqlalchemy import CheckConstraint


def test_create_strips_and_validates_name() -> None:
    assert ItemCreate(name="  widget ").name == "widget"
    with pytest.raises(ValidationError):
        ItemCreate(name="   ")
    with pytest.raises(ValidationError):
        ItemCreate(name="x" * 201)


def test_create_forbids_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        ItemCreate.model_validate({"name": "a", "status": "archived"})


def test_update_tracks_only_sent_fields() -> None:
    update = ItemUpdate.model_validate({"status": "archived"})
    assert update.model_dump(exclude_unset=True) == {"status": ItemStatus.ARCHIVED}


def test_update_allows_clearing_description_but_not_name_or_status() -> None:
    assert ItemUpdate.model_validate({"description": None}).model_dump(exclude_unset=True) == {
        "description": None
    }
    for field in ("name", "status"):
        with pytest.raises(ValidationError, match=f"{field} cannot be null"):
            ItemUpdate.model_validate({field: None})


def test_check_constraint_is_generated_from_the_enum() -> None:
    table = Item.metadata.tables["items"]
    checks = [
        c
        for c in table.constraints
        if isinstance(c, CheckConstraint) and c.name == "ck_items_status"
    ]
    assert len(checks) == 1
    assert str(checks[0].sqltext) == "status IN ('active', 'archived')"
