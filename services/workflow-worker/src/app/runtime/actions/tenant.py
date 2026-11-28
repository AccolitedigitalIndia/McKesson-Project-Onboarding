"""``create_tenant``, ``create_user``: who the customer is."""

from __future__ import annotations

from mckesson_db.constants import UserStatus
from mckesson_db.workflow_constants import EventActionType
from pydantic import BaseModel, ConfigDict

from app.errors import ApiError
from app.runtime.actions.base import ActionExecutor, Context, NoParams
from app.tenant_code import tenant_code_for


class CreateTenant(ActionExecutor):
    """The customer's new external tenant, its code made from the opportunity id.

    One tenant for each onboarding. The same event sent again finds the tenant it made.
    """

    action_type = EventActionType.CREATE_TENANT
    params_model = NoParams

    async def execute(self, ctx: Context) -> None:
        event = ctx.event
        if event.subject.kind != "opportunity":
            raise ApiError(422, "subject_not_allowed", "A start event needs subject.opportunity_id")
        if event.tenant is None:
            raise ApiError(422, "tenant_required", "A start event needs tenant.name")
        ctx.tenant_uid, ctx.tenant_created = await ctx.repo.create_tenant(
            tenant_code_for(event.subject.ident), event.tenant.name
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
