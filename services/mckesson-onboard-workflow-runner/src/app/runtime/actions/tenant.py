"""``create_tenant``, ``create_user``: who the customer is."""

from __future__ import annotations

from mckesson_db.constants import UserStatus
from mckesson_db.workflow_constants import EventActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import DBAPIError

from app.errors import ApiError
from app.repository.identifiers import TenantIdRepository
from app.runtime.actions.base import ActionExecutor, Context, NoParams
from app.tenant_code import looks_derived, tenant_code_for

log = get_logger(__name__)


class CreateTenant(ActionExecutor):
    """The customer's new external tenant: its code made from the opportunity id (or the one the
    event names), found again by ``tenant.salesforce_account_id`` (REQUIRED, 422: without it a
    returning customer would become a second customer).

    The user-service commits the tenant at once, outside the runner's transaction, so a later
    failure leaves a tenant with no case. The runner therefore marks the tenant as this Salesforce
    Account's in a transaction of its own (``remember_tenant``); a retry finds the marker.
    A tenant that already has the code and no marker of this account is taken only if it is plainly
    ours (see ``_is_ours``); anything else is someone else's: 409 ``tenant_code_taken``, never
    marked. A sender-chosen code in the shape of another opportunity's own code is refused too
    (409 ``tenant_code_reserved``). The calls to the user-service run inside the event's
    transaction: the dedupe check that decides whether the event is processed has to come first.
    Each call is bounded by the client's timeout (5 s)."""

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
        own_code = tenant_code_for(event.subject.ident)
        code = event.tenant.code or own_code
        # a returning customer, or the tenant an earlier try of this event made and marked: found
        # by its Salesforce Account, BEFORE the code is judged (a second opportunity of a known
        # customer may carry the code of the first one)
        known = await ids.tenant_of("salesforce_account", sf_id)
        if known is not None:
            ctx.tenant_uid, ctx.tenant_created = known, False
            return
        if code != own_code and looks_derived(code):
            # the code of ANOTHER opportunity (it carries that id's hash): only its own event may
            # make or take it, or a sender could pre-empt or hijack another customer's tenant
            raise ApiError(
                409, "tenant_code_reserved", "This tenant code is reserved for another opportunity"
            )
        # one event at a time works on a code, until its transaction ends: two events cannot both
        # see "no case yet" and take the same tenant
        await ctx.repo.lock_tenant_code(code)
        known = await ids.tenant_of("salesforce_account", sf_id)  # again: a marker may have come
        if known is not None:
            ctx.tenant_uid, ctx.tenant_created = known, False
            return
        ctx.tenant_uid, ctx.tenant_created = await ctx.repo.create_tenant(code, event.tenant.name)
        if not ctx.tenant_created:
            reused_orphan = await self._is_ours(ctx, ids, code, own_code, sf_id)
            if reused_orphan:
                log.warning(
                    "tenant_orphan_reused",
                    tenant_uid=str(ctx.tenant_uid),
                    opportunity_id=event.subject.ident,
                )
        try:
            await ctx.repo.remember_tenant(ctx.tenant_uid, sf_id)
        except DBAPIError as exc:
            if "tenant_id_salesforce_account_uk" in str(exc.orig):
                raise ApiError(
                    409,
                    "salesforce_account_taken",
                    "Another tenant has this Salesforce Account",
                ) from None
            raise

    @staticmethod
    async def _is_ours(
        ctx: Context, ids: TenantIdRepository, code: str, own_code: str, sf_id: str
    ) -> bool:
        """Raise 409 unless the existing tenant of ``code`` is this event's. True if it is an
        orphan (no case yet), False if it holds a case of this opportunity.

        A tenant marked with ANOTHER Salesforce Account is never ours: that account's event made it
        (and may have rolled back). Only a tenant with no account marker at all can be an orphan
        that died before the marker: it must hold a case of this opportunity, or be the code made
        from this opportunity, with no case and no contact."""
        assert ctx.tenant_uid is not None
        taken = ApiError(
            409, "tenant_code_taken", "This tenant code already belongs to another tenant"
        )
        marked = [
            row.id_value
            for row in await ids.for_tenant(ctx.tenant_uid)
            if row.id_type == "salesforce_account"
        ]
        if any(value != sf_id for value in marked):
            raise taken
        opportunities = await ctx.repo.case_opportunities(ctx.tenant_uid)
        if ctx.event.subject.ident in opportunities:
            return False
        if (
            not marked  # a marked tenant of this account would have been found before
            and not opportunities
            and code == own_code
            and not await ctx.repo.identity.tenant_has_external_user(ctx.tenant_uid)
        ):
            return True
        raise taken


class CreateUserParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_primary: bool = True


class CreateUser(ActionExecutor):
    """The contact as an external user of the tenant, ``pending_approval``: recorded, not invited.

    There is one external user per email, so a person who is already a user is added to this tenant
    instead of being made again, but ONLY when a system event (Salesforce) or a member of the super
    tenant says so: an event a person with a limited scope posted never links an existing contact
    to a tenant (409
    ``contact_exists_elsewhere``; the route refuses it before any action runs, this is the second
    line). The invitation is a step of the workflow, not of this action.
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
            allow_link=not ctx.scoped_person,
            caller_kind=ctx.caller_kind,
            event_ref=ctx.event.dedupe_key,
        )
