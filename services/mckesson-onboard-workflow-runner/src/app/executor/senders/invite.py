"""``invite_user``: invite the onboarding's primary contact to sign in.

The controller queues it when Step 1 is complete (Step 2 starts) and again each time Step 2
restarts (a retry, a resend, a corrected bounce). The sender asks the invitation service
(``services/mckesson-onboard-invitation-service``: it records the person and Okta emails the
invitation; the link lifetime is the Step 2 setting ``invitation_link_lifetime``) to invite the
contact, who is the primary user of the onboarding's tenant (created at Step 1). Step 2 waits for
the answer as the event ``okta.invitation.sent`` (``INVITATION_SENT_EVENT``), which starts its
reach-out and lock-out clocks (48 and 72 hours until the Configurator changes them).

Three ways it can run:

* **Manual mode** (``WORKER_ADAPTERS=manual``): the sender raises a task for a person
  (``ADAPTER_ROLE``, staff who play the outside system's part), in place of the invitation service.
  Approving it raises ``okta.invitation.sent``. A retry finds the task it made.
* **With the invitation service** (``INVITATION_SERVICE_URL`` and ``INVITATION_SERVICE_API_KEY``):
  the real call. The row's ``idempotency_key`` goes with it. The event is raised only when the
  service accepted the request AND sent an invitation. Otherwise:

  * a failure that can pass (the service or Okta is down or rate limited, a timeout) is raised
    as it is: the executor tries again with backoff;
  * a failure that cannot (a refused request, an address that is already a member, a wrong key) is
    a ``PermanentFailure``: the row is dead-lettered and Step 2 raises its "invitation failed" task
    (Retry or Terminate);
  * ``X-Address-Had-Account: true`` means the service found an existing account, linked it and sent
    **no email**. Nobody was invited, so the event is NOT raised: it is a permanent failure, and a
    person decides.

* **Neither**: the mock. Nothing is sent; it raises the event itself so the flow can be tried end
  to end. The app refuses to start without the service outside ``ENVIRONMENT=local`` unless the
  adapters are ``manual`` or ``simulated`` (see ``config.get_settings``).

The first invitation (the contact is ``pending_approval``) is ``POST /invitationService``: the
service moves them to ``invited`` and Okta emails them. Any later send finds them ``invited`` and is
``POST /invitationService/resend``. Never log the email.
"""

from __future__ import annotations

from mckesson_db.workflow_constants import ActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from workflow_engine import step2_settings as step2

from app.adapters.base import ADAPTER_ROLE, ADAPTER_USER_TYPE
from app.contact_names import person_names
from app.errors import ApiError, is_outage
from app.executor.base import ActionSender, PermanentFailure, SendContext
from app.identity import current as current_identity
from app.invitation_client import InvitationClient, InvitationServiceError, InviteResult
from app.repository.intake import IntakeRepository
from app.repository.parameters import whole_number
from app.repository.tasks import TaskRepository
from app.runtime.intake import accept_event
from app.schemas import EventIn, Subject

log = get_logger(__name__)

INVITATION_SENT = "INVITATION_SENT"
# The contact's status (``onboard.user.status``): made at Step 1 pending_approval, moved to
# invited by the invitation service when the first invitation goes out.
PENDING_APPROVAL = "pending_approval"
INVITED = "invited"
# What the invitation service answers (409) to a first invitation for an address that is already a
# member of the tenant and invited: here it means the earlier attempt's email went out.
ALREADY_MEMBER = "already_member"
# The event that says the invitation was sent: S21 waits for it. Raised by the invitation service
# once it is connected (TODO(invitation)); until then by the task a person completes, or the mock.
INVITATION_SENT_EVENT = "okta.invitation.sent"


class InviteUserPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    what: str | None = None
    goes_to: str | None = None


class InviteUserSender(ActionSender):
    action_type = ActionType.INVITE_USER
    # The real call is made when the invitation service is configured; with neither it and manual
    # mode, the sender is the mock (see the module docstring). It passes ctx.item.idempotency_key.
    is_mock = False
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
        if ctx.services.adapters.manual and not ctx.services.auto_approve_invitation:
            await self._raise_human_task(ctx)
            return
        if ctx.services.adapters.manual:
            log.info(
                "invitation_auto_approved",
                onboarding_case_uid=str(ctx.item.onboarding_case_uid),
                tenant_uid=str(ctx.item.tenant_uid),
            )
        client = ctx.services.invitations
        if client is None:
            # TODO(invitation): the mock, for a laptop. Nothing is sent.
            log.info(
                "invitation_sent",
                result=INVITATION_SENT,
                mock=True,
                onboarding_case_uid=str(ctx.item.onboarding_case_uid),
                tenant_uid=str(ctx.item.tenant_uid),
            )
            await self._raise_sent(ctx, "Invitation sent (mock)")
            return
        await self._invite(ctx, client)

    async def _primary_contact(self, ctx: SendContext) -> tuple[str, str, str]:
        """The email, status and name of the tenant's primary user (made at Step 1). Personal data:
        never logged."""
        found = await current_identity().primary_contact(ctx.item.tenant_uid)
        if found is None:
            raise PermanentFailure("the onboarding has no primary contact to invite")
        return found.email, found.status, found.display_name

    async def _invite(self, ctx: SendContext, client: InvitationClient) -> None:
        """The real call. Raises the event only when an invitation really went out.

        The first invitation (the contact is ``pending_approval``) is
        ``POST /invitationService``, which moves them to ``invited``. Every later send (a retry
        after a temporary failure, a resend, a corrected bounce) finds them ``invited`` and is
        ``POST /invitationService/resend``.

        The choice is made from the contact's status when the send starts, with one exception: a
        **retry of the first invitation**. If the first attempt reached the service and its answer
        was lost, the contact is already ``invited`` and a resend would email them a second time
        (the service's idempotency memory is in its process, so it cannot be relied on across a
        restart or a replica). So a retry (``retry_count`` > 0) of a row that is the first
        invitation of the tenant (no earlier ``invite_user`` row is done) repeats the **first**
        call. The service answers it from the durable state of the contact: still without an
        Okta status (the Okta call failed): it delivers; with one (the email went out): 409
        ``already_member``, which here means the invitation was already sent, so the event is
        raised and nothing is emailed again.
        """
        email, status, display_name = await self._primary_contact(ctx)
        # the name Step 1 recorded, so Okta and the activation email use it (not "Test User")
        first_name, last_name = person_names(display_name, email)
        retry_of_first = (
            status == INVITED and ctx.item.retry_count > 0 and not await self._invited_before(ctx)
        )
        already_sent = False
        try:
            if status == PENDING_APPROVAL or retry_of_first:
                result = await client.invite(
                    email=email,
                    tenant_uid=ctx.item.tenant_uid,
                    idempotency_key=ctx.item.idempotency_key,
                    first_name=first_name,
                    last_name=last_name,
                )
            elif status == INVITED:
                result = await client.resend(
                    email=email,
                    tenant_uid=ctx.item.tenant_uid,
                    idempotency_key=ctx.item.idempotency_key,
                    first_name=first_name,
                    last_name=last_name,
                )
            else:
                # signed up already, or disabled: there is nobody to invite
                raise PermanentFailure(f"the primary contact is {status}: nothing to send")
        except InvitationServiceError as exc:
            if retry_of_first and exc.code == ALREADY_MEMBER:
                already_sent = True  # the earlier attempt's email went out; its answer was lost
                result = InviteResult(had_account=False)
                log.info(
                    "invitation_already_sent",
                    onboarding_case_uid=str(ctx.item.onboarding_case_uid),
                    tenant_uid=str(ctx.item.tenant_uid),
                )
            elif exc.retryable:
                raise  # a failed attempt: the executor tries again later
            else:
                raise PermanentFailure(
                    f"the invitation service refused the invitation: {exc.code}"
                ) from None
        if result.had_account:
            log.warning(
                "invitation_not_sent",
                reason="address_already_has_an_account",
                onboarding_case_uid=str(ctx.item.onboarding_case_uid),
                tenant_uid=str(ctx.item.tenant_uid),
            )
            raise PermanentFailure(
                "the invitation service sent no invitation: the address already has an account"
            )
        # the link lifetime is read now, so a change applies to the next invitation; Okta owns the
        # link, so it is shown with the event and logged, and the reach-out time is held below it
        hours = await whole_number(
            ctx.session,
            step2.LINK_LIFETIME_KEY,
            ctx.item.onboarding_case_uid,
            step2.DEFAULT_LINK_LIFETIME_HOURS,
        )
        await self._raise_sent(ctx, f"Invitation sent (the link is valid {hours} hours)")
        log.info(
            "invitation_sent",
            result=INVITATION_SENT,
            mock=False,
            link_lifetime_hours=hours,
            call="resend" if status == INVITED and not retry_of_first else "first",
            already_sent=already_sent,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            tenant_uid=str(ctx.item.tenant_uid),
        )

    async def _invited_before(self, ctx: SendContext) -> bool:
        """Has an earlier ``invite_user`` row of this tenant been done? Then this row is not the
        tenant's first invitation but a resend, and a retry of it is a resend again."""
        found = await ctx.session.execute(
            text(
                "SELECT 1 FROM runtime.outbox_action WHERE action_type = 'invite_user' "
                "AND tenant_uid = :t AND status = 'done' AND uid <> :u LIMIT 1"
            ),
            {"t": ctx.item.tenant_uid, "u": ctx.item.uid},
        )
        return found.first() is not None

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
