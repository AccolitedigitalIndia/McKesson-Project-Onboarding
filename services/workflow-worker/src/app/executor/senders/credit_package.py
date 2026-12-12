"""``send_credit_package``: build the credit package and send it to the credit team.

The controller queues it when S10 starts (the credit information is in and validated, and the
credit application is signed).

TODO(credit-package): MOCK. Nothing is built or sent. The sender answers ``CREDIT_PACKAGE_SENT``
and the row is marked done, so the flow can be tried end to end. When McKesson says what the
package holds (B43: the documents and values, for each customer) and where it goes (the credit
queue, GetPaid or Salesforce): gather the current values and the verified documents of the
onboarding (by id, never log a value or a file name), send them with the row's
``idempotency_key`` so a retry sends once, and keep the id of what was sent.
"""

from __future__ import annotations

from mckesson_db.workflow_constants import ActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict

from app.executor.base import ActionSender, SendContext

log = get_logger(__name__)

CREDIT_PACKAGE_SENT = "CREDIT_PACKAGE_SENT"


class SendCreditPackagePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    what: str | None = None
    goes_to: str | None = None


class SendCreditPackageSender(ActionSender):
    action_type = ActionType.SEND_CREDIT_PACKAGE
    is_mock = True  # TODO: the real sender must pass ctx.item.idempotency_key
    payload_model = SendCreditPackagePayload
    payload: SendCreditPackagePayload

    async def send(self, ctx: SendContext) -> None:
        # TODO(credit-package): replace this mock with building and sending the package.
        log.info(
            "credit_package_sent",
            result=CREDIT_PACKAGE_SENT,
            mock=True,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            tenant_uid=str(ctx.item.tenant_uid),
        )
