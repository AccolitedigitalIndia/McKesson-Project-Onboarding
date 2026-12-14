"""One source message to one canonical event (``EventIn``).

Pure: no I/O, no clock. The result is the same for the same message, so a message delivered twice
gives the same ``dedupe_key`` and the runner keeps one. Step 1 maps one event, E01.

Nothing here puts a value in an error: an unmappable message names its fields and its type only
(ADR-0005: the message carries names and emails).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from app.ingest.contract import SecureVocData, SourceMessage
from app.schemas import EventIn

SOURCE = "salesforce"


class UnmappableMessage(Exception):
    """The message can never become an event: dead-letter it. ``code`` is a snake_case reason."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


def dedupe_key(message: SourceMessage) -> str:
    return f"{SOURCE}:{message.id}"


def _secure_voc(message: SourceMessage) -> dict[str, Any]:
    data = SecureVocData.model_validate(message.data)
    values: dict[str, Any] = {
        "legal_name": data.legal_name,
        "address": data.address.model_dump(exclude_none=True) if data.address else None,
        "specialty": data.specialty,
        "est_drug_spend": data.est_drug_spend,
        "services": data.services,
        "location_count": data.location_count,
        "existing_customer": data.existing_customer,
        "primary_contact_email": data.contact.email,
    }
    tenant: dict[str, Any] = {"name": data.account_name}
    if data.account_id:
        tenant["salesforce_account_id"] = data.account_id
    contact = {
        "email": data.contact.email,
        "first_name": data.contact.first_name,
        "last_name": data.contact.last_name,
    }
    return {
        "subject": {"opportunity_id": data.opportunity_id},
        "customer_type": data.customer_type,
        "tenant": tenant,
        "contact": {k: v for k, v in contact.items() if v is not None},
        "values": {k: v for k, v in values.items() if v is not None},
    }


# message type -> the part of the envelope that comes from its data. Add an event here.
_MAPPERS: dict[str, Callable[[SourceMessage], dict[str, Any]]] = {
    "salesforce.opportunity.secure_voc": _secure_voc,
}


def supported_types() -> frozenset[str]:
    return frozenset(_MAPPERS)


def map_message(message: SourceMessage) -> EventIn:
    mapper = _MAPPERS.get(message.type)
    if mapper is None:
        raise UnmappableMessage("unsupported_type", message.type)
    try:
        body = mapper(message)
        return EventIn.model_validate(
            {
                "event_type": message.type,
                "dedupe_key": dedupe_key(message),
                "occurred_at": message.occurred_at,
                **body,
            }
        )
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        raise UnmappableMessage("invalid_data", ", ".join(fields)) from None
