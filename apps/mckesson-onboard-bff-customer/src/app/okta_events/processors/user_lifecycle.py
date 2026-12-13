"""Okta user lifecycle events: OnBoard follows what happens to the account in Okta (MPL344-D1).

`user.lifecycle.activate`, `.suspend`, `.unsuspend`, `.deactivate`, `.delete.initiated` and
`user.account.update_password` are sent to the user-service (`POST /users/okta-status-events`),
which applies them to the external user with that Okta id and keeps them as the user's history:

* unsuspend -> `active`
* suspend, deactivate -> `disabled`. Okta's deactivate removes the password but keeps the passkey
  and email factors, and refuses any factor call while the user is deactivated. So the factors
  are reset (through the invitation-service) when the person is reactivated: an activate that
  takes a `disabled` user back to `invited` or `active`. The reactivation is then a fresh set-up
  (the activation link, or the next sign-in after the emailed code). Suspend
  keeps everything: it is the temporary block, undone by unsuspend.
* delete -> back to `invited` with the Okta id forgotten, so the person can be invited again
* activate, password change: the event does not tell the outcome. activate ends in PROVISIONED (a
  new invitation; a reactivation, where Okta kept the passkey but the person must choose a
  password) or in ACTIVE; a password change can be what makes a reactivated person ACTIVE. So
  Okta's real status is read first (through the invitation-service, one call) and sent along:
  PROVISIONED -> `invited`, ACTIVE -> `active`. A new invitee also becomes `active` when their
  sign-up completes in this app (`activate_on_signup`).

The user follows the newest event by Okta's time, and a redelivered event changes nothing (the
user-service checks both). An event without a usable `published` time cannot be placed in that
order, so it is logged (`okta_event_occurred_at_missing`) and skipped. The factor reset of a
reactivation is recorded on the event once done (`factors_reset_at`), so a redelivery, however
late (a replay from Okta's console), does not wipe a passkey the person has set up since.
A user who loses access through the event has their sessions ended here.

Lock-out and password expiry (`user.account.lock`, `user.account.expire_password`) are not handled:
Open Question Q5.

Server to server with this service's own USER_SERVICE_TOKEN as `X-Service-Token` (Okta's call has
no user session). A failure a retry can cure raises, so the hook answers 5xx and Okta redelivers
the batch; a permanent one (bad token, bad request) is logged and skipped. Ids only
are sent and logged: never the person's email or name.
"""

from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Any, ClassVar

import httpx
from app.data import onboard_users
from app.logging import get_logger
from app.okta_events import factor_reset
from app.okta_events.base import EventResult, OktaEvent
from app.okta_events.factory import register
from app.service_calls import user_service_url
from app.signin import recovery_state_client
from app.signin.config import load_signin_config
from app.signin.gateway import GatewayError

log = get_logger(__name__)

LIFECYCLE_EVENTS = (
    "user.lifecycle.activate",
    "user.lifecycle.suspend",
    "user.lifecycle.unsuspend",
    "user.lifecycle.deactivate",
    "user.lifecycle.delete.initiated",
    "user.account.update_password",
)

# The events whose outcome only Okta's status tells (read before calling the user-service).
NEEDS_OKTA_STATUS = frozenset({"user.lifecycle.activate", "user.account.update_password"})

# Okta waits about 3 seconds for the whole batch; each call must stay well inside that.
_TIMEOUT = httpx.Timeout(2.0, connect=1.0)
_STATUS_READ_TIMEOUT = httpx.Timeout(1.5, connect=0.5)

_ACTIVE = "active"
_DISABLED = "disabled"
_INVITED = "invited"
_ACTIVATE = "user.lifecycle.activate"
_APPLIED = "applied"
_RETRYABLE_4XX = frozenset({408, 429})


class OktaStatusEventError(Exception):
    """The user-service could not record the event: the hook answers 5xx and Okta redelivers."""


def _occurred_at(published: str | None) -> str | None:
    """Okta's `published` time as ISO 8601 with its offset, or None when missing or unusable."""
    if not published:
        return None
    try:
        parsed = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.isoformat() if parsed.tzinfo is not None else None


@register
class UserLifecycleProcessor:
    """Hands one lifecycle event to the user-service; ends sessions when it took access away."""

    event_types: ClassVar[tuple[str, ...]] = LIFECYCLE_EVENTS

    async def process(self, event: OktaEvent) -> EventResult:
        if event.result != "SUCCESS" or not event.okta_user_id or not event.event_id:
            return EventResult.NOOP
        occurred_at = _occurred_at(event.published)
        if occurred_at is None:
            log.error("okta_event_occurred_at_missing", event_id=event.event_id)
            return EventResult.NOOP
        okta_status: str | None = None
        if event.event_type in NEEDS_OKTA_STATUS:
            okta_status = await _read_okta_status(event)
            if okta_status is None:  # Okta has no such user, or no way to ask (already logged)
                return EventResult.NOOP
        data = await _send_to_user_service(event, okta_status, occurred_at)
        if data is None:  # unknown Okta id, or a permanent refusal (already logged)
            return EventResult.NOOP
        user = data.get("user") or {}
        # Whatever this delivery did: a user who is not active keeps no session. Ending sessions
        # is safe to repeat, so a redelivery after a failure here (the status already committed,
        # `duplicate`) still ends them.
        if user.get("status") != _ACTIVE and user.get("uid"):
            ended = await onboard_users.end_sessions_for_user(str(user["uid"]))
            if ended:
                log.info(
                    "okta_status_sessions_ended",
                    event_id=event.event_id,
                    user_uid=user["uid"],
                    sessions=ended,
                )
        # A reactivation (activate taking a disabled user back) wipes the old factors, so the
        # person sets up from scratch. Okta ends it in PROVISIONED (`invited`: the activation
        # email's link leads to the set-up) or straight in ACTIVE (`active`: their next sign-in
        # asks for the emailed code, then the same set-up screens). Not at deactivate: Okta
        # refuses every factor call on a deactivated user. A redelivery (`duplicate`) carries the
        # first delivery's outcome and status_before, so it retries a failed reset (Okta
        # redelivers once, within seconds: before anyone could have set up again).
        if (
            event.event_type == _ACTIVATE
            and data.get("outcome") == _APPLIED
            and data.get("status_before") == _DISABLED
            and user.get("status") in (_INVITED, _ACTIVE)
            and not data.get("factors_reset_at")
        ):
            try:
                done = await factor_reset.reset_factors(
                    str(event.okta_user_id), event_id=event.event_id
                )
            except factor_reset.FactorResetError as e:
                raise OktaStatusEventError("factor reset failed") from e
            if done:
                await _record_factors_reset(event)
            else:
                # Not retryable (not configured, refused, or Okta has no such user): the
                # reactivated person may keep their old passkey. An ERROR so it can be alerted on.
                log.error(
                    "okta_factor_reset_skipped",
                    event_id=event.event_id,
                    okta_user_id=event.okta_user_id,
                )
        if data.get("duplicate") or data.get("outcome") != _APPLIED:
            return EventResult.NOOP
        return EventResult.APPLIED


async def _record_factors_reset(event: OktaEvent) -> None:
    """Tell the user-service the reset is done, so a redelivery does not repeat it.

    A failure is logged and swallowed: the reset itself succeeded, and raising would make Okta
    redeliver an event whose only remaining effect is a repeat of the reset. The cost is that a
    redelivery after such a failure resets again (a rare double failure: the record call, right
    after the reset call that worked). Two concurrent deliveries of one event can also both reset
    before either records: a narrow window that is accepted.
    """
    token = os.getenv("USER_SERVICE_TOKEN", "").strip()
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(
                f"{user_service_url()}/users/okta-status-events/{event.event_id}/factors-reset",
                headers={"X-Service-Token": token},
            )
    except httpx.HTTPError as e:
        log.error(
            "okta_factors_reset_not_recorded",
            event_id=event.event_id,
            reason="unreachable",
            error_type=type(e).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        return
    duration_ms = round((time.perf_counter() - started) * 1000)
    if response.is_success:
        log.info("okta_factors_reset_recorded", event_id=event.event_id, duration_ms=duration_ms)
    else:
        log.error(
            "okta_factors_reset_not_recorded",
            event_id=event.event_id,
            reason="bad_status",
            status_code=response.status_code,
            duration_ms=duration_ms,
        )


async def _read_okta_status(event: OktaEvent) -> str | None:
    """Okta's current status for the event's user; None when Okta has no such user (deleted
    since) or the invitation-service is not configured (logged as an ERROR: a permanent failure).

    Unreachable or failing raises OktaStatusEventError, so Okta redelivers the event.
    """
    try:
        state = await recovery_state_client.get_account_state_by_okta_id(
            load_signin_config(), str(event.okta_user_id), timeout=_STATUS_READ_TIMEOUT
        )
    except GatewayError:
        # Not configured, or an answer that could not be read (already logged by the client).
        log.error(
            "okta_status_event_not_recorded", event_id=event.event_id, reason="no_okta_status"
        )
        return None
    except httpx.HTTPError as e:
        raise OktaStatusEventError("Okta status could not be read") from e
    if state is None:
        log.info(
            "okta_status_event_skipped",
            event_id=event.event_id,
            okta_user_id=event.okta_user_id,
            reason="okta_user_not_found",
        )
        return None
    return state.status


async def _send_to_user_service(
    event: OktaEvent, okta_status: str | None, occurred_at: str
) -> dict[str, Any] | None:
    """The user-service's answer; None for an unknown Okta id or a permanent failure.

    A failure a redelivery can cure (unreachable, timeout, 5xx, 408, 429) raises, so the hook
    answers 5xx and Okta tries again. One it cannot (no token configured, 401/403 bad token, 422
    bad request) is logged as an ERROR and skipped: retrying would only block the batch. The Okta
    event id in the log line finds the event in Okta's System Log.
    """
    token = os.getenv("USER_SERVICE_TOKEN", "").strip()
    if not token:
        log.error(
            "okta_status_event_not_recorded", event_id=event.event_id, reason="not_configured"
        )
        return None
    body: dict[str, str] = {
        "okta_user_id": str(event.okta_user_id),
        "okta_event_id": str(event.event_id),
        "event_type": event.event_type,
        "occurred_at": occurred_at,
    }
    if okta_status is not None:
        body["okta_status"] = okta_status
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(
                f"{user_service_url()}/users/okta-status-events",
                json=body,
                headers={"X-Service-Token": token},
            )
    except httpx.HTTPError as e:
        log.error(
            "okta_status_event_not_recorded",
            event_id=event.event_id,
            reason="unreachable",
            error_type=type(e).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        raise OktaStatusEventError("user-service unreachable") from e
    duration_ms = round((time.perf_counter() - started) * 1000)
    if response.status_code == 404:
        log.info(
            "okta_status_event_unmatched",
            event_id=event.event_id,
            okta_user_id=event.okta_user_id,
            duration_ms=duration_ms,
        )
        return None
    if not response.is_success:
        # The user-service does not send `detail.retryable` (the invitation-service does, see
        # factor_reset._is_retryable): the status decides here.
        retryable = response.status_code >= 500 or response.status_code in _RETRYABLE_4XX
        log.error(
            "okta_status_event_not_recorded",
            event_id=event.event_id,
            reason="bad_status",
            status_code=response.status_code,
            retryable=retryable,
            duration_ms=duration_ms,
        )
        if retryable:
            raise OktaStatusEventError(f"user-service answered {response.status_code}")
        return None
    data: dict[str, Any] = response.json()
    user = data.get("user") or {}
    log.info(
        "okta_status_event_recorded",
        event_id=event.event_id,
        event_type=event.event_type,
        user_uid=user.get("uid"),
        okta_status=okta_status,
        outcome=data.get("outcome"),
        duplicate=data.get("duplicate"),
        status_before=data.get("status_before"),
        status_after=user.get("status"),
        duration_ms=duration_ms,
    )
    return data
