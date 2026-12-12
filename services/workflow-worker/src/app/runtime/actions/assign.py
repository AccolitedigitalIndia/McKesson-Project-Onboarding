"""``assign_owner``: the person who owns the case.

A team lead completes a task and names an Onboarding Specialist; the completion event carries the
user in ``data.owner_user_uid`` and this action sets it on the case. Only an active internal user
can own a case. A later assignment replaces the earlier one (the log line tells the change).
"""

from __future__ import annotations

import uuid

from mckesson_db.workflow_constants import EventActionType
from onboard_logging import get_logger

from app.errors import ApiError
from app.runtime.actions.base import ActionExecutor, Context, NoParams

log = get_logger(__name__)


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
        previous = await ctx.repo.assign_owner(case, owner)
        log.info(
            "case_owner_assigned",
            onboarding_case_uid=str(case.uid),
            owner_user_uid=str(owner),
            previous_owner_user_uid=str(previous) if previous else None,
        )
