"""Loaders for the static seed fixtures under `apps/mckesson-onboard-bff-customer/src/app/data/`.

Each loader validates the JSON against the Pydantic schemas in shared_api,
so startup fails loudly if a fixture drifts from the schema.

Mutation contract:

Cached values are returned as fresh lists — the cache stores immutable tuples
so a caller that mutates the returned list (append/pop/sort) cannot corrupt
subsequent calls.

**Individual model instances are shared references.** A caller that mutates
a nested field (for example `load_customers()[0].contacts.append(...)` or
`load_customers()[0].business_info.dba = "..."`) corrupts the cache for every
subsequent caller. If you need to mutate, call `model_copy(deep=True)` on
the record first:

    customer = load_customers()[0].model_copy(deep=True)
    customer.contacts.append(new_contact)  # safe — local copy

Revisit in H1: consider `frozen=True` on the shared model_config once we
know which code paths legitimately need to mutate and which are read-only.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from shared_api.schemas import (
    AIInsightItem,
    ArchetypeDefinition,
    CustomerProfile,
    RequirementsConfigItem,
)

_DATA_DIR = Path(__file__).parent


def _load_json(name: str) -> list[dict[str, Any]]:
    with (_DATA_DIR / name).open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError(f"Fixture '{name}' must be a JSON array, got {type(data).__name__}")
    return data


@lru_cache(maxsize=1)
def _customers_cached() -> tuple[CustomerProfile, ...]:
    return tuple(CustomerProfile.model_validate(item) for item in _load_json("customers.json"))


@lru_cache(maxsize=1)
def _archetypes_cached() -> tuple[ArchetypeDefinition, ...]:
    return tuple(ArchetypeDefinition.model_validate(item) for item in _load_json("archetypes.json"))


@lru_cache(maxsize=1)
def _requirements_cached() -> tuple[RequirementsConfigItem, ...]:
    return tuple(
        RequirementsConfigItem.model_validate(item) for item in _load_json("requirements.json")
    )


@lru_cache(maxsize=1)
def _insights_cached() -> tuple[AIInsightItem, ...]:
    return tuple(AIInsightItem.model_validate(item) for item in _load_json("insights.json"))


def load_customers() -> list[CustomerProfile]:
    return list(_customers_cached())


def load_archetypes() -> list[ArchetypeDefinition]:
    return list(_archetypes_cached())


def load_requirements() -> list[RequirementsConfigItem]:
    return list(_requirements_cached())


def load_insights() -> list[AIInsightItem]:
    return list(_insights_cached())
