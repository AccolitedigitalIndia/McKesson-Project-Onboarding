"""``assign_owner``: the person who owns the case.

A team lead completes a task and names an Onboarding Specialist; the completion event carries the
user in ``data.owner_user_uid`` and this action sets it on the case. Only an active internal user
with a role in the case's tenant can own a case. The runner asks user-service about the user and
decides from the answer, and case-service writes the owner: the runner writes nothing of the case
itself. A later assignment replaces the earlier one (case-service logs the change).

The write is case-service's own transaction, committed before the runner's: if the runner then
fails, the event is retried and the same owner again changes nothing, so the retry is safe. The
earlier owner is only reported by case-service's log line, not kept here.
"""

from __future__ import annotations

import uuid

from mckesson_db.access import owner_qualifying_tenants
from mckesson_db.workflow_constants import EventActionType
from mckesson_logging import get_logger

from app.clients.user_service import StaffInTenant, staff_in_pool
from app.errors import ApiError
from app.runtime.actions.base import ActionExecutor, Context, NoParams

log = get_logger(__name__)


async def _staff(ctx: Context, owner: uuid.UUID, role: str | None = None) -> StaffInTenant | None:
    """What user-service says about ``owner`` in the tenants a case's owner may come from: the
    tenant that works the case, then the McKesson tenant (a McKesson Team Lead may pick from it;
    the event does not say who assigned, so everyone any Team Lead may pick is accepted).
    ``None``: no such user, or the case has no such tenant."""
    tenant = await ctx.repo.owning_tenant_uid(ctx.require_onboarding().uid)
    if tenant is None:
        return None
    pool = sorted(owner_qualifying_tenants(tenant), key=lambda t: t != tenant)
    return await staff_in_pool(ctx.require_clients().users, pool, owner, role)


def _refused(case_uid: uuid.UUID, owner: uuid.UUID, reason: str) -> None:
    log.warning(
        "case_owner_refused",
        onboarding_case_uid=str(case_uid),
        owner_user_uid=str(owner),
        reason=reason,
    )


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
        # gets only the general check: an active internal user with a role in the case's tenant.
        role = str(ctx.event.data["owner_role"]) if ctx.event.data.get("owner_role") else None
        staff = await _staff(ctx, owner, role)
        if role and not (staff and staff.may_own(role)):
            _refused(case.uid, owner, "role_not_held")
            raise ApiError(422, "owner_not_allowed", f"The owner must hold the role {role}")
        if not (staff and staff.may_own()):
            _refused(case.uid, owner, "not_active_staff_with_role")
            raise ApiError(
                422,
                "owner_not_allowed",
                "The owner must be an active internal user with a role in the case's tenant",
            )
        previous = await ctx.require_clients().case.set_owner(case.uid, owner)
        log.info(
            "case_owner_assignment_sent",
            onboarding_case_uid=str(case.uid),
            owner_user_uid=str(owner),
            previous_owner_user_uid=str(previous) if previous else None,
        )
