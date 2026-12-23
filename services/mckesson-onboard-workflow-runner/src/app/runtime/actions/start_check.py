"""``check_start_event``: the first action of the start event, before anything is created.

It does two things, in this order:

1. the **shape** of a start event: an opportunity subject, a tenant with its Salesforce Account id,
   and a contact. A missing one is a 422 before anything is written. (``create_tenant`` and S01's
   ``create_user`` keep their own checks: they run in other places and must not trust this one.)
2. the **gate**: an opportunity that already has an onboarding case is an *existing customer*. Its
   start event is stored in the inbox as ``ignored`` and nothing more happens for it: no tenant, no
   case, no user, no workflow.

The runner stops at the first action that sets ``ctx.ignored_reason``.
"""

from __future__ import annotations

from mckesson_db.workflow_constants import EventActionType

from app.errors import ApiError
from app.runtime.actions.base import ActionExecutor, Context, NoParams

EXISTING_CUSTOMER = "existing_customer"


class CheckStartEvent(ActionExecutor):
    """Refuse a start event that cannot start a case; ignore one that would start a second."""

    action_type = EventActionType.CHECK_START_EVENT
    params_model = NoParams

    async def execute(self, ctx: Context) -> None:
        event = ctx.event
        if event.subject.kind != "opportunity":
            raise ApiError(422, "subject_not_allowed", "A start event needs subject.opportunity_id")
        if event.tenant is None:
            raise ApiError(422, "tenant_required", "A start event needs tenant.name")
        if event.tenant.salesforce_account_id is None:
            raise ApiError(
                422,
                "salesforce_account_id_required",
                "A start event needs tenant.salesforce_account_id: it is what makes a returning "
                "customer the same customer",
            )
        if event.contact is None:
            raise ApiError(422, "contact_required", "A start event needs contact.email")
        # TODO(salesforce-payload): "existing customer" is, for now, an opportunity id that already
        # has a case. The Salesforce payload (a flag? the account's other opportunities?) is not
        # confirmed, and whether a legacy customer outside this system counts is a product
        # question; see the MPL-1061 design, D1 and D2. Change this check, and only this, then.
        # The lock is the runner's own (two start events of one opportunity are taken one at a
        # time); the case itself is case-service's. A case that has no start event of ours yet (an
        # earlier attempt made it, then failed) is not an existing customer: this event starts it.
        await ctx.repo.lock_opportunity(event.subject.ident)
        existing = await ctx.require_clients().case.case_by_opportunity(event.subject.ident)
        if existing is not None and await ctx.repo.has_start_event(
            existing.case_uid, ctx.definition.event_type
        ):
            ctx.case_uid, ctx.tenant_uid = existing.case_uid, existing.tenant_uid
            ctx.ignored_reason = EXISTING_CUSTOMER
