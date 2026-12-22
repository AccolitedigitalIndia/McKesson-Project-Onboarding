"""The input format of the event listener: one canonical envelope for every event.

The listener does not read source messages. Whatever sends an event (Salesforce, the portal,
DocuSign, Command Center, an adapter) is first turned into this shape by the integration layer;
the listener only checks it and stores it. So nothing here depends on how a source names things.

::

    {
      "event_type": "salesforce.opportunity.secure_voc",   # a config.event_definition
      "dedupe_key": "salesforce:salesforce.opportunity.secure_voc:006-4411",  # accepted once
      "occurred_at": "2026-11-28T09:30:00Z",               # optional: when, at the source
      "subject": {"opportunity_id": "006-4411"},           # which onboarding: exactly one of three
      "status": "approved",                                # only if the event type has statuses
      "customer_type": "independent_pharmacy",             # start events only
      "tenant": {"name": "Patel Ophthalmology"},           # start events: the customer's new tenant
      "contact": {"email": "..."},                         # start events: the primary user
      "actor": "s.shah",                                   # who did it at the source (a decision)
      "reason": "awaiting_customer",                       # why: hold and cancel (a reason code)
      "values": {"specialty": "ophthalmology"},            # data field key -> value
      "identifiers": {"hin": "HIN0001"},                   # the customer numbers: type -> value
      "data": {}                                           # anything else the source sent
    }
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal, Self

from mckesson_db.workflow_constants import TenantIdType
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

KEY = r"^[a-z0-9_]+$"


class ExternalRef(BaseModel):
    """An id in another system that was recorded against the onboarding (a DocuSign envelope)."""

    model_config = ConfigDict(extra="forbid")

    system: str = Field(pattern=KEY, max_length=60)
    id: str = Field(min_length=1, max_length=200)


class Subject(BaseModel):
    """Which onboarding the event is about: exactly one of the three, nothing to guess."""

    model_config = ConfigDict(extra="forbid")

    opportunity_id: str | None = Field(default=None, min_length=1, max_length=200)
    onboarding_id: uuid.UUID | None = None
    external_ref: ExternalRef | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        given = [x for x in (self.opportunity_id, self.onboarding_id, self.external_ref) if x]
        if len(given) != 1:
            raise ValueError("give exactly one of opportunity_id, onboarding_id, external_ref")
        return self

    @property
    def kind(self) -> Literal["opportunity", "onboarding", "external_ref"]:
        if self.opportunity_id:
            return "opportunity"
        return "onboarding" if self.onboarding_id else "external_ref"

    @property
    def system(self) -> str:
        """The system the id belongs to, as stored on the inbox row."""
        return self.external_ref.system if self.external_ref else self.kind

    @property
    def ident(self) -> str:
        if self.external_ref:
            return self.external_ref.id
        return str(self.opportunity_id or self.onboarding_id)


class TenantIn(BaseModel):
    """The customer's tenant, which a start event creates.

    Its code comes from the opportunity (``app.tenant_code``) unless the sender names one, which is
    used as it is: this layer does not check its format. A code that belongs to another tenant is
    refused (409), so two onboardings never share a tenant."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    code: str | None = None
    # The customer's (parent) Account in Salesforce. The tenant is found by it, so a returning
    # customer is one tenant with several onboardings; a new one is made and keeps this id.
    salesforce_account_id: str | None = Field(default=None, min_length=1, max_length=100)


class Contact(BaseModel):
    """The person on the onboarding request. Becomes the primary user of the customer's tenant."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)


class AccountIn(BaseModel):
    """An account of the onboarding: the parent (``parent`` left out), or a child site under it."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=KEY, max_length=60)
    name: str = Field(min_length=1, max_length=200)
    parent: str | None = Field(default=None, pattern=KEY, max_length=60)  # the parent's key
    salesforce_id: str | None = Field(default=None, min_length=1, max_length=100)
    # What the site brings itself: its own values, kept against its account. They are the
    # site-level data fields (``data_field.inherit`` is false for these): a child never reads them
    # from its parent. The SAP account number is not here: the account number step returns it.
    address: dict[str, Any] | None = None
    dea_number: str | None = Field(default=None, min_length=1, max_length=40)
    license_state: str | None = Field(default=None, min_length=1, max_length=40)
    license_type: str | None = Field(default=None, min_length=1, max_length=60)


class EventIn(BaseModel):
    """An event, in the canonical format."""

    model_config = ConfigDict(extra="forbid")

    event_type: str = Field(pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+){1,3}$", max_length=120)
    dedupe_key: str = Field(min_length=1, max_length=200)
    occurred_at: datetime | None = None
    subject: Subject
    status: str | None = Field(default=None, pattern=KEY, max_length=60)
    customer_type: str | None = Field(default=None, pattern=KEY, max_length=60)
    tenant: TenantIn | None = None
    contact: Contact | None = None
    # Who did it at the source (a staff member's user key), for an event that records a decision.
    actor: str | None = Field(default=None, min_length=1, max_length=200)
    # Why, as a reason code key (config.reason_code): required by an event that holds or cancels
    # the onboarding (its record_decision has a ``reason_scope``), ignored by the others.
    reason: str | None = Field(default=None, pattern=KEY, max_length=60)
    # data field key -> value. A start event writes them as version 1 of the onboarding's values.
    values: dict[str, Any] = Field(default_factory=dict)
    # The numbers the customer is known by (a HIN), type -> value. The type is a TenantIdType.
    # An event type records them only if it has a ``record_identifier`` action.
    identifiers: dict[str, str] = Field(default_factory=dict)
    # The child site (its account key) the identifiers are for. Left out: they are the customer's.
    # A child site does not have to have a HIN: without one it uses the customer's.
    account: str | None = Field(default=None, pattern=KEY, max_length=60)
    # The accounts of the onboarding: one parent account and its child sites. A start event writes
    # them with ``create_account``. Left out: none are made.
    accounts: list[AccountIn] = Field(default_factory=list, max_length=200)
    # Anything else the source sent. Stored as it is, never read by the listener.
    data: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _value_keys(self) -> Self:
        import re

        bad = sorted(k for k in self.values if not re.fullmatch(KEY, k))
        if bad:
            raise ValueError(f"values keys must be data field keys: {', '.join(bad)}")
        kinds = {t.value for t in TenantIdType}
        unknown = sorted(k for k in self.identifiers if k not in kinds)
        if unknown:
            raise ValueError(f"identifiers must be of a known type: {', '.join(unknown)}")
        if any(not v.strip() or len(v) > 100 for v in self.identifiers.values()):
            raise ValueError("an identifier is between 1 and 100 characters")
        if self.accounts:
            keys = [a.key for a in self.accounts]
            if len(set(keys)) != len(keys):
                raise ValueError("account keys must be different")
            parents = [a for a in self.accounts if a.parent is None]
            if len(parents) != 1:
                raise ValueError("the accounts have exactly one parent account (no parent key)")
            for a in self.accounts:
                if a.parent is not None and a.parent != parents[0].key:
                    raise ValueError("a child site's parent is the parent account")
                if a.parent is not None and not a.salesforce_id:
                    raise ValueError(
                        f"site_salesforce_id_required: the child site {a.key} needs a "
                        "Salesforce Account id"
                    )
            # one Salesforce Account is one record: no site shares its id with another site, the
            # parent account or the customer
            sites = [a for a in self.accounts if a.parent is not None]
            taken = {
                parents[0].salesforce_id,
                self.tenant.salesforce_account_id if self.tenant else None,
            }
            taken.discard(None)
            seen: set[str] = set()
            for a in sites:
                sf = a.salesforce_id or ""
                if sf in seen or sf in taken:
                    raise ValueError(
                        f"duplicate_salesforce_id: the Salesforce Account id {sf} of the child "
                        f"site {a.key} is used twice in this event"
                    )
                seen.add(sf)
        return self


class InvitationBounceIn(BaseModel):
    """A bounced invitation email, as the customer BFF reports it after recording it on the user.
    It names the person, not a case: the runner finds the cases that wait on that person."""

    model_config = ConfigDict(extra="forbid")

    user_uid: uuid.UUID
    # The source's own id of the bounce (Okta's event uuid): with the case, the event's dedupe key
    # "<id>:<case uuid>" (37 more characters), which EventIn caps at 200: so 160 here.
    okta_event_id: str = Field(min_length=1, max_length=160)
    # When Okta published the bounce. Required: without it a late hook for an address that has
    # been corrected since would raise a task. Must carry a timezone.
    occurred_at: AwareDatetime


class InvitationBounceOut(BaseModel):
    # The cases the bounce was sent to (a repeat of a bounce names the same ones again).
    case_uids: list[uuid.UUID]


class EventAccepted(BaseModel):
    # None for an "ignored" event: a cancelled timer is not stored.
    inbox_uid: uuid.UUID | None
    status: Literal["accepted", "duplicate", "ignored"]
    # None until the event can be tied to an onboarding (it may arrive before its start event).
    onboarding_case_uid: uuid.UUID | None
    # True when this event created the onboarding.
    started: bool
    # The tenant of the onboarding (None while the event is not tied to one).
    tenant_uid: uuid.UUID | None = None
    # Why an ignored event was ignored (``existing_customer``); None otherwise.
    reason: str | None = None


class TimerEventIn(BaseModel):
    """What the timer-listener sends for one due Service Bus message: the three ids the runner put
    in it. The runner delivers it only if it recorded that timer (``POST /timer-events``)."""

    model_config = ConfigDict(extra="forbid")

    event_type: str = Field(min_length=1, max_length=200)
    onboarding_id: uuid.UUID
    dedupe_key: str = Field(min_length=1, max_length=200)
