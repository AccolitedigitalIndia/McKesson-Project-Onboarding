"""``create_onboarding``: the onboarding itself (the case is made by case-service)."""

from __future__ import annotations

from mckesson_db.workflow_constants import EventActionType

from app.errors import ApiError
from app.runtime.actions.base import ActionExecutor, Context, NoParams


class CreateOnboarding(ActionExecutor):
    """The onboarding for the opportunity, in the tenant, on the published workflow of its type.

    Needs the tenant (``create_tenant`` before it, or an onboarding that exists already). An
    opportunity that already has an onboarding gets that one back, never a second.
    """

    action_type = EventActionType.CREATE_ONBOARDING
    params_model = NoParams

    async def execute(self, ctx: Context) -> None:
        event = ctx.event
        tenant_uid = ctx.require_tenant(self.action_type)
        if event.subject.kind != "opportunity":
            raise ApiError(422, "subject_not_allowed", "A start event needs subject.opportunity_id")
        if event.customer_type is None:
            raise ApiError(422, "customer_type_required", "A start event needs customer_type")
        # case-service pins the published workflow of the type (409 no_workflow, 422
        # unknown_customer_type) and finds the case an earlier attempt of this event made
        case = await ctx.require_clients().case.create_case(
            tenant_uid=tenant_uid,
            opportunity_id=event.subject.ident,
            customer_type=event.customer_type,
        )
        ctx.case_uid, ctx.tenant_uid = case.case_uid, case.tenant_uid
        # the gate let this event through, so this is its onboarding's first start event
        ctx.created = True
