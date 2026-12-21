"""Shared builders for the ingest tests."""

from __future__ import annotations

import json
from typing import Any

from mckesson_kafka import RawMessage

START = "salesforce.opportunity.secure_voc"
# E01 for the hero opportunity: one event for an opportunity, whatever id the sender put on it
DEDUPE_KEY = "salesforce:salesforce.opportunity.secure_voc:006-4411"


def start_message(message_id: str | None = None, **data: Any) -> dict[str, Any]:
    """The hero customer's E01 message, in the wrapper MuleSoft publishes. It has no ``id`` unless
    one is given: the sender is not known to send one, and nothing reads it."""
    body: dict[str, Any] = {
        "opportunity_id": "006-4411",
        "account_id": "001-4411",
        "account_name": "Patel Ophthalmology",
        "customer_type": "independent_pharmacy",
        "contact": {
            "email": "dr.patel@example.invalid",
            "first_name": "Amit",
            "last_name": "Patel",
        },
        "legal_name": "Patel Ophthalmology",
        "address": {"line1": "100 Main St", "city": "Austin", "state": "TX", "zip": "78701"},
        "specialty": "ophthalmology",
        "est_drug_spend": 1250000,
        "services": ["technology"],
        "location_count": 3,
        "existing_customer": False,
        "npi": "1234567893",
    }
    body.update(data)
    message: dict[str, Any] = {
        "type": START,
        "schema_version": 1,
        "occurred_at": "2026-11-28T09:30:00Z",
        "data": body,
    }
    if message_id is not None:
        message["id"] = message_id
    return message


def raw(payload: dict[str, Any] | bytes, offset: int = 0) -> RawMessage:
    value = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return RawMessage(topic="salesforce.opportunity", partition=0, offset=offset, value=value)
