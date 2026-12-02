"""``invite_user``: invite the onboarding's primary contact to sign in.

The controller queues it when the primary contact is approved (S21 done). The sender is meant to ask
the invitation service (``services/invitation-service``: it invites a user through user-service and
Okta) to invite the contact, who is the pending primary user of the onboarding's tenant.

TODO(invitation): MOCK. Nothing is sent. The sender answers ``INVITATION_SENT`` and the row is
marked done, so the flow can be tried end to end. When the invitation service can be called from the
worker (and accepts a user waiting for approval): find the pending primary user of
``ctx.item.tenant_uid`` (by id, never log the email), call the service with the row's
``idempotency_key`` so a retry invites once, and raise an event when the user has signed in (S05
waits for it).
"""

from __future__ import annotations

from mckesson_db.workflow_constants import ActionType
from onboard_logging import get_logger
from pydantic import BaseModel, ConfigDict

from app.executor.base import ActionSender, SendContext

log = get_logger(__name__)

INVITATION_SENT = "INVITATION_SENT"


class InviteUserPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    what: str | None = None
    goes_to: str | None = None


class InviteUserSender(ActionSender):
    action_type = ActionType.INVITE_USER
    payload_model = InviteUserPayload
    payload: InviteUserPayload

    async def send(self, ctx: SendContext) -> None:
        # TODO(invitation): replace this mock with the call to the invitation service.
        log.info(
            "invitation_sent",
            result=INVITATION_SENT,
            mock=True,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            tenant_uid=str(ctx.item.tenant_uid),
        )
