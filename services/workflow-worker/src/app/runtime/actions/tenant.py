"""``create_tenant``, ``create_user``: who the customer is."""

from __future__ import annotations

from mckesson_db.constants import UserStatus
from mckesson_db.workflow_constants import EventActionType
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import DBAPIError

from app.errors import ApiError
from app.repository.identifiers import TenantIdRepository
from app.runtime.actions.base import ActionExecutor, Context, NoParams
from app.tenant_code import tenant_code_for


class CreateTenant(ActionExecutor):
    """The customer's new external tenant, its code made from the opportunity id (or the one the
    event names).

    One tenant for each customer, found by ``tenant.salesforce_account_id`` (a returning customer);
    a new one keeps it. The id is REQUIRED (422 ``salesforce_account_id_required``): without it a
    returning customer would become a second customer and nothing could add the id later. The
    same event sent again finds the tenant it made. A code that
    already belongs to a tenant that is not this opportunity's is refused (409
    ``tenant_code_taken``), so a sender-chosen code can never put two onboardings in one tenant."""

    action_type = EventActionType.CREATE_TENANT
    params_model = NoParams

    async def execute(self, ctx: Context) -> None:
        event = ctx.event
        if event.subject.kind != "opportunity":
            raise ApiError(422, "subject_not_allowed", "A start event needs subject.opportunity_id")
        if event.tenant is None:
            raise ApiError(422, "tenant_required", "A start event needs tenant.name")
        ids = TenantIdRepository(ctx.repo.session)
        sf_id = event.tenant.salesforce_account_id
        if sf_id is None:
            raise ApiError(
                422,
                "salesforce_account_id_required",
                "A start event needs tenant.salesforce_account_id: it is what makes a returning "
                "customer the same customer",
            )
        known = await ids.tenant_of("salesforce_account", sf_id)
        if known is not None:
            # a returning customer: this opportunity is another onboarding of it
            ctx.tenant_uid, ctx.tenant_created = known, False
            return
        code = event.tenant.code or tenant_code_for(event.subject.ident)
        ctx.tenant_uid, ctx.tenant_created = await ctx.repo.create_tenant(code, event.tenant.name)
        try:
            await ids.record(
                ctx.tenant_uid, None, "salesforce_account", sf_id, "salesforce", "verified"
            )
        except DBAPIError as exc:
            if "tenant_id_salesforce_account_uk" in str(exc.orig):
                raise ApiError(
                    409,
                    "salesforce_account_taken",
                    "Another tenant has this Salesforce Account",
                ) from None
            raise
        if not ctx.tenant_created:
            # the code was already there: fine only if it is this opportunity's own tenant
            if event.subject.ident not in await ctx.repo.case_opportunities(ctx.tenant_uid):
                raise ApiError(
                    409, "tenant_code_taken", "This tenant code already belongs to another tenant"
                )


class CreateUserParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_primary: bool = True


class CreateUser(ActionExecutor):
    """The contact as an external user of the tenant, ``pending_approval``: recorded, not invited.

    There is one external user per email, so a person who is already a user is added to this tenant
    instead of being made again. The invitation is a step of the workflow, not of this action.
    """

    action_type = EventActionType.CREATE_USER
    params_model = CreateUserParams
    params: CreateUserParams

    async def execute(self, ctx: Context) -> None:
        tenant_uid = ctx.require_tenant(self.action_type)
        contact = ctx.event.contact
        if contact is None:
            raise ApiError(422, "contact_required", "A start event needs contact.email")
        name = " ".join(x for x in (contact.first_name, contact.last_name) if x)
        _, ctx.user_created = await ctx.repo.create_user(
            tenant_uid,
            contact.email,
            name or contact.email.split("@", 1)[0],
            self.params.is_primary,
            UserStatus.PENDING_APPROVAL.value,
        )
