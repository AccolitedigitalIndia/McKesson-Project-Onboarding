"""``complete_tasks``: the engine closes tasks that were waiting on documents.

Used by the signing step: the customer's "sign these documents" task is done only when every
document is signed and the DocuSign check of its signature passed. The action runs on each check
answer, so it closes the task on the answer that completes the set, and does nothing before that.
"""

from __future__ import annotations

from mckesson_db.workflow_constants import EventActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field

from app.repository.documents import DocumentRepository
from app.repository.tasks import TaskRepository
from app.runtime.actions.base import ActionExecutor, Context

log = get_logger(__name__)


class CompleteTasksParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: str = Field(pattern=r"^S[0-9]{2}$")  # the step the tasks belong to
    title: str = Field(min_length=1)  # the tasks' exact title
    # Guards: run only for this event status / this document type (``data.document_type``).
    only_status: str | None = None
    only_document: str | None = None
    # Document keys whose CURRENT version must have its check passed / be signed. A document the
    # onboarding does not have is not satisfied.
    require_passed: list[str] = Field(default_factory=list)
    require_signed: list[str] = Field(default_factory=list)


class CompleteTasks(ActionExecutor):
    action_type = EventActionType.COMPLETE_TASKS
    params_model = CompleteTasksParams
    params: CompleteTasksParams

    def _guard(self, ctx: Context) -> str | None:
        if self.params.only_status is not None and ctx.event.status != self.params.only_status:
            return "status_not_matched"
        if (
            self.params.only_document is not None
            and ctx.event.data.get("document_type") != self.params.only_document
        ):
            return "document_not_matched"
        return None

    async def execute(self, ctx: Context) -> None:
        case = ctx.require_onboarding()
        reason = self._guard(ctx)
        if reason is None and (self.params.require_passed or self.params.require_signed):
            current = {
                d.key: d for d in await DocumentRepository(ctx.repo.session).current(case.uid)
            }
            passed_ok = all(
                key in current and current[key].validation_status == "passed"
                for key in self.params.require_passed
            )
            signed_ok = all(
                key in current and current[key].signed for key in self.params.require_signed
            )
            if not (passed_ok and signed_ok):
                reason = "documents_not_ready"
        if reason is not None:
            # DEBUG: every signature check of the step runs this, and most of them are not the one
            # that completes the set (a wrong status, another document, documents still open)
            log.debug(
                "tasks_auto_complete_skipped",
                step=self.params.step,
                reason=reason,
                onboarding_case_uid=str(case.uid),
            )
            return
        count = await TaskRepository(ctx.repo.session).complete_by_title(
            case.uid, self.params.step, self.params.title
        )
        log.info(
            "tasks_auto_completed",
            count=count,
            step=self.params.step,
            onboarding_case_uid=str(case.uid),
        )
