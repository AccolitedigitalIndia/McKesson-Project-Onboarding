"""``assign_owner``: the person who owns the case.

A team lead completes a task and names an Onboarding Specialist; the completion event carries the
user in ``data.owner_user_uid`` and this action sets it on the case. Only an active internal user
can own a case. A later assignment replaces the earlier one (the log line tells the change).
"""

from __future__ import annotations

import uuid

from mckesson_db.access import TenantScope, owner_qualifying_tenants
from mckesson_db.workflow_constants import EventActionType
from mckesson_logging import get_logger

from app.errors import ApiError
from app.repository.staff import StaffRepository
from app.runtime.actions.base import ActionExecutor, Context, NoParams

log = get_logger(__name__)


async def _holds(ctx: Context, owner: uuid.UUID, role: str) -> bool:
    """Whether ``owner`` holds ``role`` inside the tenant that works the case."""
    tenant = await ctx.repo.case_owner(ctx.require_onboarding().uid)
    if tenant is None:
        return False
    # the case's tenant, or the McKesson tenant (the pool a McKesson Team Lead picks from)
    scope = TenantScope(everything=False, tenant_uids=owner_qualifying_tenants(tenant))
    # fresh: who may own a case is decided here, so a role just removed stops counting at once and a
    # person just given it counts at once (the round robin picked from the live list)
    return await StaffRepository(ctx.repo.identity).holds(owner, role, scope, fresh=True)


class AssignOwner(ActionExecutor):
    action_type = EventActionType.ASSIGN_OWNER
    params_model = NoParams
    params: NoParams

    async def execute(self, ctx: Context) -> None:
        case = ctx.require_onboarding()
        raw = ctx.event.data.get("owner_user_uid")
        try:
            owner = uuid.UUID(str(raw))
        except ValueError:
            raise ApiError(
                422, "owner_required", "Name the user who owns the case (owner_user_uid)"
            ) from None
        # The role comes from the task that raised the event (its answer options are workflow
        # configuration, and ``approve_task`` puts the role in the event itself). It is checked
        # before anything is written. An ``/events`` caller (an administrator) who leaves it out
        # gets only the general check in ``assign_owner``: an active internal user with a role in
        # the case's tenant.
        role = ctx.event.data.get("owner_role")
        if role and not await _holds(ctx, owner, str(role)):
            raise ApiError(422, "owner_not_allowed", f"The owner must hold the role {role}")
        previous = await ctx.repo.assign_owner(case, owner)
        log.info(
            "case_owner_assigned",
            onboarding_case_uid=str(case.uid),
            owner_user_uid=str(owner),
            previous_owner_user_uid=str(previous) if previous else None,
        )
