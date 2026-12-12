"""``create_credit_application``: create the Credit Application of the onboarding in Salesforce.

The controller queues it when S10 starts. In Salesforce the Credit Application is a record, made by
the ``PS_Onboarding`` screen flow, and the approval process runs on it (the Salesforce audit).

TODO(credit-application): MOCK. Nothing is created. The sender answers
``CREDIT_APPLICATION_CREATED`` and the row is marked done. When the Salesforce call exists and
McKesson says who creates the record (and whether the Onboarding Plan is needed first): create it
from the onboarding's values with the row's ``idempotency_key``, then keep the Salesforce id of the
Credit Application as an ``external_ref`` of the onboarding, so the approval
(``salesforce.credit.decided``) can be tied to it.
"""

from __future__ import annotations

from mckesson_db.workflow_constants import ActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict

from app.executor.base import ActionSender, SendContext

log = get_logger(__name__)

CREDIT_APPLICATION_CREATED = "CREDIT_APPLICATION_CREATED"


class CreateCreditApplicationPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    what: str | None = None
    goes_to: str | None = None


class CreateCreditApplicationSender(ActionSender):
    action_type = ActionType.CREATE_CREDIT_APPLICATION
    is_mock = True  # TODO: the real sender must pass ctx.item.idempotency_key
    payload_model = CreateCreditApplicationPayload
    payload: CreateCreditApplicationPayload

    async def send(self, ctx: SendContext) -> None:
        # TODO(credit-application): replace this mock with the Salesforce call.
        log.info(
            "credit_application_created",
            result=CREDIT_APPLICATION_CREATED,
            mock=True,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            tenant_uid=str(ctx.item.tenant_uid),
        )
