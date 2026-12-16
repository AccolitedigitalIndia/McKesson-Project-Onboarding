"""``create_tenant``: who the customer is (the tenant is made by user-service)."""

from __future__ import annotations

import re

from mckesson_db.workflow_constants import EventActionType
from mckesson_logging import get_logger

from app.errors import ApiError
from app.runtime.actions.base import ActionExecutor, Context, NoParams
from app.tenant_code import tenant_code_for

log = get_logger(__name__)

# what the tenant table takes as a code (and user-service checks again)
TENANT_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,24}$")


class CreateTenant(ActionExecutor):
    """The customer's external tenant, asked of user-service (``POST /tenants``): its code is made
    from the opportunity id (or the one the event names).

    One tenant for each customer, found by its Salesforce Account id (a returning customer). The id
    is REQUIRED (422 ``salesforce_account_id_required``): without it a returning customer would
    become a second customer. The same event sent again finds the tenant it made. A refusal of the
    service (409 ``tenant_code_taken``...) is the sender's refusal; an outage is a 503 at intake
    (the sender retries, and the route is idempotent)."""

    action_type = EventActionType.CREATE_TENANT
    params_model = NoParams

    async def execute(self, ctx: Context) -> None:
        event = ctx.event
        if event.subject.kind != "opportunity":
            raise ApiError(422, "subject_not_allowed", "A start event needs subject.opportunity_id")
        if event.tenant is None:
            raise ApiError(422, "tenant_required", "A start event needs tenant.name")
        sf_id = event.tenant.salesforce_account_id
        if sf_id is None:
            raise ApiError(
                422,
                "salesforce_account_id_required",
                "A start event needs tenant.salesforce_account_id: it is what makes a returning "
                "customer the same customer",
            )
        code = event.tenant.code or tenant_code_for(event.subject.ident)
        if not TENANT_CODE.fullmatch(code):
            raise ApiError(
                422,
                "tenant_code_rejected",
                "The database does not accept this tenant code: it takes capital letters, "
                "digits and _, starting with a letter, up to 25 characters",
            )
        result = await ctx.require_clients().users.create_tenant(
            tenant_code=code, name=event.tenant.name, salesforce_account_id=sf_id
        )
        ctx.tenant_uid, ctx.tenant_created = result.tenant_uid, result.created
