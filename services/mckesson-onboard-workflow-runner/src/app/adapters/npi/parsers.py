"""Reads the registry's answer into the shape the workflow's rules read (ADR-0011 D14).

The registry's payload is its own business and can change. A parser per API version maps it to one
stable, small answer (``npi_result``); steps and rules never see the registry's shape. A new version
is a new parser, chosen by ``NPI_API_VERSION``.

The reader is tolerant: unknown fields are ignored, an optional field that is missing becomes None.
Only what the answer cannot be used without is required (a result with its ``number``). If that is
missing, or the shape is wrong, the answer is ``UnexpectedResponseError``: the call fails and the
team lead is told, rather than a made-up answer being recorded. Messages name fields, never values.

The registry answers HTTP 200 for everything, including a request it refuses (an ``Errors`` list)
and an NPI it does not know (``result_count`` 0).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from integration_core import PermanentError, UnexpectedResponseError

ADAPTER = "npi"
OPERATION = "npi.lookup"

Parser = Callable[[object], dict[str, Any] | None]


def _unexpected(what: str, code: str) -> UnexpectedResponseError:
    return UnexpectedResponseError(what, adapter=ADAPTER, operation=OPERATION, code=code)


def _name(basic: dict[str, Any]) -> str | None:
    organization = basic.get("organization_name")
    if organization:
        return str(organization)
    person = " ".join(str(p) for p in (basic.get("first_name"), basic.get("last_name")) if p)
    return person or None


def _location(addresses: object) -> dict[str, Any] | None:
    """The practice location (the registry also lists a mailing address): its street, city, state
    and zip. The first address if none is marked as the location."""
    if not isinstance(addresses, list):
        return None
    found = [a for a in addresses if isinstance(a, dict)]
    chosen = next((a for a in found if a.get("address_purpose") == "LOCATION"), None)
    chosen = chosen or (found[0] if found else None)
    if chosen is None:
        return None
    return {
        "address_1": chosen.get("address_1"),
        "city": chosen.get("city"),
        "state": chosen.get("state"),
        "postal_code": chosen.get("postal_code"),
    }


def _primary_taxonomy(taxonomies: object) -> dict[str, Any] | None:
    if not isinstance(taxonomies, list):
        return None
    found = [t for t in taxonomies if isinstance(t, dict)]
    chosen = next((t for t in found if t.get("primary") is True), None)
    chosen = chosen or (found[0] if found else None)
    if chosen is None:
        return None
    return {"code": chosen.get("code"), "description": chosen.get("desc")}


def parse_v2_1(body: object) -> dict[str, Any] | None:
    """The answer of API version 2.1. None: the registry does not know the number."""
    if not isinstance(body, dict):
        raise _unexpected("the answer is not an object", "not_an_object")
    if body.get("Errors"):
        # it refused the request (say, a number that is not 10 digits): repeating it is no use
        raise PermanentError(
            "the registry refused the request", adapter=ADAPTER, operation=OPERATION, code="refused"
        )
    results = body.get("results")
    if results is None and body.get("result_count") is None:
        raise _unexpected("missing field: results", "missing_results")
    if not results:
        return None
    if not isinstance(results, list) or not isinstance(results[0], dict):
        raise _unexpected("field results is not a list of objects", "bad_results")
    first = results[0]
    number = first.get("number")
    if number is None:
        raise _unexpected("missing field: number", "missing_number")
    basic = first.get("basic")
    basic = basic if isinstance(basic, dict) else {}
    return {
        "npi": str(number),
        "enumeration_type": first.get("enumeration_type"),
        "status": basic.get("status"),
        "name": _name(basic),
        "primary_taxonomy": _primary_taxonomy(first.get("taxonomies")),
        "location": _location(first.get("addresses")),
        "last_updated": basic.get("last_updated"),
        "source": "npi_registry",
        "api_version": "2.1",
    }


PARSERS: dict[str, Parser] = {"2.1": parse_v2_1}
