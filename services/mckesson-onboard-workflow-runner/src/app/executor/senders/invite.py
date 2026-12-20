"""``invite_user``: invite the onboarding's primary contact to sign in.

The controller queues it as soon as the primary contact is approved (S21). The sender is meant to
ask the invitation service (``services/mckesson-onboard-invitation-service``: it invites a user
through
user-service and Okta) to invite the contact, who is the pending primary user of the onboarding's
tenant. S21 is not done until the invitation has flowed back as the event ``okta.invitation.sent``
(``INVITATION_SENT_EVENT``).

**Manual mode** (``WORKER_ADAPTERS=manual``): the sender raises a task for a person
(``ADAPTER_ROLE``, staff who play the outside system's part), in place of the invitation service.
It belongs to no step or action of a workflow. Approving it raises ``okta.invitation.sent``, which
is what lets S21 finish. A retry finds the task it made.

TODO(invitation): MOCK. Nothing is sent. The sender answers ``INVITATION_SENT``, raises
``okta.invitation.sent`` itself and the row is marked done, so the flow can be tried end to end.
When the invitation service can be called from the worker (and accepts a user waiting for
approval): find the pending primary user of ``ctx.item.tenant_uid`` (by id, never log the email),
call the service with the row's ``idempotency_key`` so a retry invites once, and raise the event
when it has invited the contact. S05 waits for the user to sign in.
"""

from __future__ import annotations

from mckesson_db.workflow_constants import ActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from app.adapters.base import ADAPTER_ROLE, ADAPTER_USER_TYPE
from app.errors import ApiError, is_outage
from app.executor.base import ActionSender, PermanentFailure, SendContext
from app.identity import current as current_identity
from app.repository.intake import IntakeRepository
from app.repository.tasks import TaskRepository
from app.runtime.intake import accept_event
from app.schemas import EventIn, Subject

log = get_logger(__name__)

INVITATION_SENT = "INVITATION_SENT"
# The event that says the invitation was sent: S21 waits for it. Raised by the invitation service
# once it is connected (TODO(invitation)); until then by the task a person completes, or the mock.
INVITATION_SENT_EVENT = "okta.invitation.sent"


class InviteUserPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    what: str | None = None
    goes_to: str | None = None


class InviteUserSender(ActionSender):
    action_type = ActionType.INVITE_USER
    is_mock = True  # TODO: the real sender must pass ctx.item.idempotency_key
    payload_model = InviteUserPayload
    payload: InviteUserPayload

    async def _raise_human_task(self, ctx: SendContext) -> None:
        """``manual`` mode: a task for a person in place of the invitation service."""
        repo = TaskRepository(ctx.session)
        if await repo.for_outbox(ctx.item.uid) is not None:
            return
        case = (
            await ctx.session.execute(
                text(
                    "SELECT c.tenant_uid, c.opportunity_id FROM runtime.onboarding_case c "
                    "WHERE c.uid = :c"
                ),
                {"c": ctx.item.onboarding_case_uid},
            )
        ).one()
        tenants = await current_identity().tenants([case[0]])
        found = (tenants[case[0]].name if case[0] in tenants else str(case[0]), case[1])
        try:
            await repo.create(
                ctx.item.onboarding_case_uid,
                "Invitation: send the sign-in invitation to the primary contact",
                role=ADAPTER_ROLE,
                user_type=ADAPTER_USER_TYPE,
                context={
                    "Customer": found[0],
                    "Opportunity": found[1],
                    "What to do": "Invite the primary contact to sign in (their email is on the "
                    "contact approval task). Approving this tells the system it was sent: "
                    "that is what lets S21 finish.",
                },
                step_instance_uid=ctx.item.workflow_step_instance_uid,
                outbox_action_uid=ctx.item.uid,
                completion_event_type=INVITATION_SENT_EVENT,
            )
        except LookupError:
            raise PermanentFailure("the onboarding does not exist") from None
        log.info(
            "invitation_task_raised",
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            tenant_uid=str(ctx.item.tenant_uid),
        )

    async def send(self, ctx: SendContext) -> None:
        if ctx.services.adapters.manual:
            await self._raise_human_task(ctx)
            return
        # TODO(invitation): replace this mock with the call to the invitation service.
        log.info(
            "invitation_sent",
            result=INVITATION_SENT,
            mock=True,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            tenant_uid=str(ctx.item.tenant_uid),
        )
        await self._raise_sent(ctx, "Invitation sent (mock)")

    async def _raise_sent(self, ctx: SendContext, description: str) -> None:
        """The event S21 waits for, through the event door, in the executor's transaction (so the
        event and the row are saved together). A retry sends the same dedupe key: counted once."""
        try:
            await accept_event(
                IntakeRepository(ctx.session),
                EventIn(
                    event_type=INVITATION_SENT_EVENT,
                    dedupe_key=f"invite:{ctx.item.uid}:sent",
                    subject=Subject(onboarding_id=ctx.item.onboarding_case_uid),
                ),
                ctx.services.event_actions,
                commit=False,
                caller_kind="system",
                description=description,
            )
        except ApiError as exc:
            if is_outage(exc):
                raise  # a service was down, not the event wrong: try again, not counted
            raise PermanentFailure(f"the invitation event was refused: {exc.code}") from None
