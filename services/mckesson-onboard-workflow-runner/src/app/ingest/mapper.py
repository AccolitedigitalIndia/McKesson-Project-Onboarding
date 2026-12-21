"""One source message to one canonical event (``EventIn``).

Pure: no I/O, no clock. The result is the same for the same message, so a message delivered twice
gives the same ``dedupe_key`` and the runner keeps one. Step 1 maps one event, E01.

What makes two messages "the same event" is a rule of their type (``Rule.key``), built from business
attributes: ids and codes only, never an email or a name (the key is stored and logged), and short
(the runner allows 200 characters). Never from the Kafka topic, partition or offset, and not from a
sender id: a replay writes new offsets, and the sender is not known to send an id. A new event type
adds its own rule; a status change, say, needs the new status and the source time in its key.

Nothing here puts a value in an error: an unmappable message names its fields and its type only
(ADR-0005: the message carries names and emails).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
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
    # the customer's identifiers (type -> value), kept unverified until step S02 looks them up
    identifiers = {"npi": data.npi} if data.npi else {}
    return {
        "subject": {"opportunity_id": data.opportunity_id},
        "customer_type": data.customer_type,
        "tenant": tenant,
        "contact": {k: v for k, v in contact.items() if v is not None},
        "values": {k: v for k, v in values.items() if v is not None},
        "identifiers": identifiers,
    }


@dataclass(frozen=True)
class Rule:
    """How one event type is read: the part of the envelope its data gives, and what makes two of
    its messages the same event.

    Consequence to know: a later message with the same key is the same event, **whatever it
    carries**. The runner answers 200 and keeps the first (``event_duplicate_ignored``, the only
    trace), so a corrected message for the same opportunity never reaches it through the ingest. A
    correction is sent straight to ``POST /events`` with a new ``dedupe_key`` (see the README,
    "Invalid records"). If the business wants a re-publish from Salesforce to count as a correction,
    this key needs a discriminator that changes with the correction (a Salesforce modification
    stamp, or a hash of the mapped values) and is the same on a MuleSoft retry.
    """

    build: Callable[[SourceMessage], dict[str, Any]]
    # the business part of the dedupe key, from what ``build`` returned
    key: Callable[[dict[str, Any]], str]


# message type -> its rule. Add an event here.
_RULES: dict[str, Rule] = {
    # One onboarding starts for an opportunity (the runner keeps one case for each), so every
    # message about the same opportunity is the same event. Reopening one after a cancel is not a
    # second start: the runner would hand back the same case.
    "salesforce.opportunity.secure_voc": Rule(
        build=_secure_voc, key=lambda body: str(body["subject"]["opportunity_id"])
    ),
}


def supported_types() -> frozenset[str]:
    return frozenset(_RULES)


def dedupe_key(message_type: str, discriminator: str) -> str:
    return f"{SOURCE}:{message_type}:{discriminator}"


def map_message(message: SourceMessage) -> EventIn:
    rule = _RULES.get(message.type)
    if rule is None:
        raise UnmappableMessage("unsupported_type", message.type)
    try:
        body = rule.build(message)
        return EventIn.model_validate(
            {
                "event_type": message.type,
                "dedupe_key": dedupe_key(message.type, rule.key(body)),
                "occurred_at": message.occurred_at,
                **body,
            }
        )
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        raise UnmappableMessage("invalid_data", ", ".join(fields)) from None
