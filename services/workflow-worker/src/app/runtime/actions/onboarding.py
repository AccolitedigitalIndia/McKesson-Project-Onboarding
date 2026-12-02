"""``create_onboarding``, ``add_external_ref``: the onboarding itself."""

from __future__ import annotations

from mckesson_db.workflow_constants import EventActionType
from pydantic import BaseModel, ConfigDict, Field

from app.errors import ApiError
from app.runtime.actions.base import ActionExecutor, Context, NoParams
from app.schemas import KEY


class CreateOnboarding(ActionExecutor):
    """The onboarding for the opportunity, in the tenant, on the published workflow of its type.

    Needs the tenant (``create_tenant`` before it, or an onboarding that exists already). An
    opportunity that already has an onboarding does not start a second one.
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
        customer_type = await ctx.repo.customer_type_uid(event.customer_type)
        if customer_type is None:
            raise ApiError(422, "unknown_customer_type", "The customer type is not known")
        version = await ctx.repo.current_version_uid(customer_type)
        if version is None:
            raise ApiError(
                409,
                "no_workflow",
                "No published workflow version is assigned to this customer type",
            )
        case, ctx.created = await ctx.repo.create_case(
            tenant_uid, event.subject.ident, customer_type, version
        )
        ctx.case_uid, ctx.tenant_uid = case.uid, case.tenant_uid


class AddExternalRefParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    system: str | None = Field(default=None, pattern=KEY, max_length=60)


class AddExternalRef(ActionExecutor):
    """The subject's id against the onboarding, so later events from that system find it."""

    action_type = EventActionType.ADD_EXTERNAL_REF
    params_model = AddExternalRefParams
    params: AddExternalRefParams

    async def execute(self, ctx: Context) -> None:
        case = ctx.require_onboarding()
        if ctx.event.subject.kind == "onboarding":
            raise ApiError(
                422,
                "subject_not_allowed",
                "There is no outside id to record: the subject is the case",
            )
        await ctx.repo.add_external_ref(
            case, self.params.system or ctx.definition.source_system, ctx.event.subject.ident
        )


class CreateAccount(ActionExecutor):
    """The accounts of the onboarding: the parent account and its child sites, from ``accounts``.

    The parent comes first, then each child with its parent. A Salesforce id of an account is kept
    in ``external_ref`` against it. The same event again finds the accounts it made. An event with
    no ``accounts`` makes none. The listener's format already checked the shape (one parent, unique
    keys), so a child always has a parent here.
    """

    action_type = EventActionType.CREATE_ACCOUNT
    params_model = NoParams

    async def execute(self, ctx: Context) -> None:
        case = ctx.require_onboarding()
        accounts = ctx.event.accounts
        parent = next((a for a in accounts if a.parent is None), None)
        if parent is None:
            return
        parent_uid, made = await ctx.repo.create_account(case, parent.key, parent.name, None)
        ctx.accounts_created += int(made)
        if parent.salesforce_id:
            await ctx.repo.add_external_ref(case, "salesforce", parent.salesforce_id, parent_uid)
        for child in (a for a in accounts if a.parent is not None):
            uid, made = await ctx.repo.create_account(case, child.key, child.name, parent_uid)
            ctx.accounts_created += int(made)
            if child.salesforce_id:
                await ctx.repo.add_external_ref(case, "salesforce", child.salesforce_id, uid)
