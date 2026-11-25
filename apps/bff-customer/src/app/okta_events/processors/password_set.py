"""`user.account.update_password`: the invitee set their password, so the invitation is complete."""

from __future__ import annotations

from typing import ClassVar

from app.data import onboard_users
from app.okta_events.base import EventResult, OktaEvent
from app.okta_events.factory import register

INVITATION_COMPLETED_EVENT = "user.account.update_password"


@register
class PasswordSetProcessor:
    """A successful password set flips the `invited` user holding that Okta id to `active`.

    Unknown ids, users who are not `invited`, failed outcomes and repeated events change nothing.
    A database error propagates so the route answers 5xx and Okta redelivers the event.
    """

    event_types: ClassVar[tuple[str, ...]] = (INVITATION_COMPLETED_EVENT,)

    async def process(self, event: OktaEvent) -> EventResult:
        if event.result != "SUCCESS" or not event.okta_user_id:
            return EventResult.NOOP
        activated = await onboard_users.activate_by_okta_user_id(event.okta_user_id)
        return EventResult.APPLIED if activated else EventResult.NOOP
