"""The contact email check (Step 1, before the release): a valid business email, not a duplicate.

When Sales answers "Release", the case is not released at once: the contact's email is checked first
(flow v2.1, ``s1_mail``). The answer is raised as ``adapters.contact_email.checked`` and recorded in
``contact_email_check``; the workflow's facts read it:

* ``valid``: a well-formed business address that no other user holds. The case is released.
* ``invalid``: not an email address.
* ``free_domain``: a free provider (gmail.com ...), not a business address.
* ``duplicate``: another user already holds the address. The contact the case itself created at the
  start is not "another": the check counts the users outside this case's tenant.

Anything but ``valid`` stops the release; the reason is in the result, so Sales sees it.

This is real (not simulated): the duplicate check asks user-service. The rule is a pinned rule
version (MPL-1083 AC7): the case's workflow version pins an approved ``contact_email`` rule version
(``config.workflow_version_rule``), and its ``free_domains`` are the list of free providers, so a
case runs on the rule version its workflow version names, whatever has been approved since. A
workflow version that pins none stops the check for good. A stopped release names the version.

TODO(rules-engine): the check itself is code. The rule text is the pinned version's, but the runner
has no evaluator that runs the rule's markdown, and nothing stores the inputs the check used
(MPL-1083 AC10): both wait for the rule engine to be connected.

Nothing here logs the address: ids and the outcome only (ADR-0005).
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.base import AdapterContext, AdapterOperation, AdapterResult
from app.adapters.onboarding import guarded
from app.executor.base import PermanentFailure

log = get_logger(__name__)

RULE = "contact_email"

# one @, no spaces, a dotted domain: not a full RFC 5322 parser, a business address is plain
_SHAPE = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")

REASONS = {
    "invalid": "The address is not a valid email address",
    "free_domain": "The address is at a free email provider, not a business address",
    "duplicate": "Another user already has this email address",
}


class EmailToCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=320)  # empty is allowed: it is answered "invalid", not refused


class EmailHolders(Protocol):
    async def other_holders_of_email(self, email: str, tenant_uid: uuid.UUID) -> int: ...


@dataclass(frozen=True)
class PinnedRule:
    """The rule version a workflow version pins: its number and the free providers it lists."""

    version: int
    free_domains: frozenset[str]


class RuleReader(Protocol):
    async def pinned(
        self, session: AsyncSession | None, case_uid: uuid.UUID
    ) -> PinnedRule | None: ...


_PINNED = text(
    "SELECT rv.version_no, rv.expression FROM runtime.onboarding_case c "
    "JOIN config.workflow_version_rule p ON p.workflow_version_uid = c.workflow_version_uid "
    "JOIN config.rule r ON r.uid = p.rule_uid AND r.rule_key = :rule "
    "JOIN config.rule_version rv ON rv.uid = p.rule_version_uid "
    "WHERE c.uid = :case AND rv.status IN ('approved', 'published')"
)


class PinnedRules:
    """Reads the approved ``contact_email`` rule version the case's workflow version pins."""

    async def pinned(self, session: AsyncSession | None, case_uid: uuid.UUID) -> PinnedRule | None:
        if session is None:
            return None
        row = (await session.execute(_PINNED, {"rule": RULE, "case": case_uid})).first()
        if row is None:
            return None
        expression = row[1] if isinstance(row[1], dict) else json.loads(row[1])
        return PinnedRule(
            int(row[0]), frozenset(str(d).lower() for d in expression["free_domains"])
        )


class ContactEmailCheck(AdapterOperation):
    key = "contact_email.check"
    inputs_model = EmailToCheck
    response_event = "adapters.contact_email.checked"
    result_field = "contact_email_check"
    mock = False  # the duplicate check asks the real user-service
    inputs: EmailToCheck
    client: Any  # ContactEmailClient: set by the factory (see ``ContactEmailClient``)

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        rule = await self.client.rules.pinned(ctx.session, ctx.onboarding_case_uid)
        if rule is None:
            raise PermanentFailure(f"the workflow version pins no approved {RULE} rule")
        status = await self.client.check(self.inputs.email, ctx.tenant_uid, rule)
        data: dict[str, Any] = {"status": status}
        if status != "valid":
            data["reason"] = REASONS[status]
            data["rule"] = f"{RULE}_v{rule.version}"
        log.info(
            "contact_email_checked",
            onboarding_case_uid=str(ctx.onboarding_case_uid),
            rule=RULE,
            rule_version=rule.version,
            outcome=status,
        )
        return AdapterResult(status, data, note=f"rule {RULE} v{rule.version}: {status}")


class ContactEmailClient:
    """The rule: shape, then free provider (the pinned list), then duplicate (asks a service)."""

    def __init__(self, users: EmailHolders, rules: RuleReader) -> None:
        self._users = users
        self.rules = rules

    async def check(self, email: str, tenant_uid: uuid.UUID, rule: PinnedRule) -> str:
        address = email.strip()
        if not _SHAPE.match(address):
            return "invalid"
        if address.rsplit("@", 1)[1].lower() in rule.free_domains:
            return "free_domain"
        others = await guarded(
            ContactEmailCheck.key, self._users.other_holders_of_email(address, tenant_uid)
        )
        return "duplicate" if others > 0 else "valid"
