"""``send_notice``: send a message from a template to an audience (the customer, Sales, a role).

The payload the controller built (``workflow_engine.actions``): the ``template`` key, the
``audience`` key and the ``variables`` filled from the onboarding. The sender is meant to render
the template (``config.notification_template``), resolve the audience to real recipients, and
send through an email or in-app channel.

TODO(notice): MOCK. Nothing is rendered or sent. The sender answers ``NOTICE_SENT`` and the row is
marked done, so the flow can be tried end to end. When a channel exists: render the template with
the variables, resolve the audience (the customer's primary contact, a role, the task owner), send
with the row's ``idempotency_key`` so a retry notifies once, and record that it went. Never log the
variables, the recipients or the rendered text: they hold personal data (ADR-0005).
"""

from __future__ import annotations

from typing import Any

from mckesson_db.workflow_constants import ActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field

from app.clients.onboarding_settings import read_settings
from app.config_client import current as current_catalog
from app.executor.base import ActionSender, SendContext

log = get_logger(__name__)

NOTICE_SENT = "NOTICE_SENT"


class SendNoticePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    template: str = Field(min_length=1)
    audience: str = Field(min_length=1)
    variables: dict[str, Any] = Field(default_factory=dict)


class SendNoticeSender(ActionSender):
    action_type = ActionType.SEND_NOTICE
    is_mock = True  # TODO: the real sender must pass ctx.item.idempotency_key
    payload_model = SendNoticePayload
    payload: SendNoticePayload

    async def _template(self, ctx: SendContext) -> str:
        """The template to send: the key the workflow names, or the one the onboarding settings map
        it to (MPL-1081/1082). A mapping to a template that no longer exists is ignored."""
        key = self.payload.template
        if ctx.services.settings_source is None:
            return key
        mapped = (await read_settings(ctx.services.settings_source)).notification_mappings.get(key)
        if mapped is None or mapped == key:
            return key
        # the catalogue is the configurator-service's: the runner never reads the config schema
        if await current_catalog().notification_template_uid(mapped) is None:
            log.warning(
                "notice_mapping_ignored",
                template=key,
                mapped_to=mapped,
                onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            )
            return key
        return mapped

    async def send(self, ctx: SendContext) -> None:
        # TODO(notice): replace this mock with rendering and sending through a real channel.
        template = await self._template(ctx)
        log.info(
            "notice_sent",
            result=NOTICE_SENT,
            mock=True,
            template=template,
            audience=self.payload.audience,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            tenant_uid=str(ctx.item.tenant_uid),
        )
