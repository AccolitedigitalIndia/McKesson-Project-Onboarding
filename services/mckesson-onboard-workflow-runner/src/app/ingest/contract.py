"""The message MuleSoft publishes: a thin wrapper that this repository owns and versions.

MuleSoft passes the Salesforce fields through in ``data``; the mapping to OnBoard's data fields is
ours (``mapper.py``), so a new field is a change here, not in MuleSoft. PROVISIONAL: the Salesforce
field names inside ``data`` are not agreed with the integration team yet. Change them here, in
``SecureVocData``, and in the mapper, and nowhere else.

Two messages are "the same event" by a rule of their type, in ``mapper.py``, not by an id the sender
makes up: MuleSoft is not known to send one. For E01 it is the opportunity: one onboarding starts
for an opportunity, so a MuleSoft retry, a Kafka redelivery and a Salesforce flow that fires again
are one event. Do not derive a key from the Kafka topic, partition or offset: a replay from the
dead-letter topic writes new offsets.

::

    {
      "id": "00U5g0000012ABC",                  # optional, never read: the dedupe key is built from
                                                # the business attributes (see ``mapper.py``)
      "type": "salesforce.opportunity.secure_voc",   # a config.event_definition
      "schema_version": 1,
      "occurred_at": "2026-11-28T09:30:00Z",
      "data": {"opportunity_id": "006-4411", ...}    # type-specific, see SecureVocData
    }
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

SUPPORTED_SCHEMA_VERSION = 1


class SourceMessage(BaseModel):
    """The wrapper. Strict: an unknown envelope field or a schema version we do not read is a
    message to dead-letter, not to guess at."""

    model_config = ConfigDict(extra="forbid")

    # accepted (the model forbids unknown fields) and ignored: see the module note
    id: Any = None  # any JSON value: an unread field must never be the reason a message is refused
    type: str = Field(pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+){1,3}$", max_length=120)
    schema_version: Literal[1]
    occurred_at: datetime | None = None
    data: dict[str, Any]


class ContactData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # not a full address check (the workflow's own steps do that): a shape that cannot be one is
    # refused here, so it is dead-lettered with a reason and not sent on as a "contact"
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    first_name: str | None = None
    last_name: str | None = None


class AddressData(BaseModel):
    """The customer's business address. Kept as one JSON value (the ``address`` data field)."""

    model_config = ConfigDict(extra="ignore")

    line1: str = Field(min_length=1)
    line2: str | None = None
    city: str = Field(min_length=1)
    state: str = Field(min_length=1)
    zip: str = Field(min_length=1)


class SecureVocData(BaseModel):
    """``data`` of ``salesforce.opportunity.secure_voc`` (E01). Fields we do not read are ignored,
    so MuleSoft can add one without breaking the consumer."""

    model_config = ConfigDict(extra="ignore")

    # part of the dedupe key, which the runner limits to 200 characters
    # trimmed: a blank id is no id, and ' 006-4411' must not be another event
    opportunity_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
    ]
    account_id: str | None = None
    account_name: str = Field(min_length=1)
    customer_type: str = Field(min_length=1)
    contact: ContactData
    # The two mandatory fields that are not the contact's email. Left out when Salesforce does not
    # have them: step S01 then raises the "mandatory fields are missing" task for Sales, which is
    # what it is for. The mapper never fills them from another field (not account_name).
    legal_name: str | None = None
    address: AddressData | None = None
    specialty: str | None = None
    # a number the workflow can compare: not negative, not NaN or infinity (JSON from some senders)
    est_drug_spend: int | float | None = Field(default=None, ge=0, allow_inf_nan=False)
    services: list[str] | None = None
    location_count: int | None = None
    existing_customer: bool | None = None
    # The organization's NPI. Step S02 looks the organization up by it and cannot finish without it.
    # Kept as typed (no format check here: the NPI registry lookup is the check); a blank one is no
    # NPI. Recorded unverified until S02 looks it up. PROVISIONAL name, like the rest of ``data``.
    npi: str | None = Field(default=None, max_length=100)

    @field_validator("npi", mode="before")
    @classmethod
    def _blank_npi_is_none(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip() or None
        return value
