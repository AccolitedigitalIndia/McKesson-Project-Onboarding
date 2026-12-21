"""Giving a bounced invitation to the cases that wait on it, and finding the ones that were missed.

The customer BFF records a bounce on the contact (``onboard.user_addon_info.invitation_bounced_at``
and the Okta event id) and then tells the runner (``POST /invitation-bounces``). Okta never sends a
bounce twice, and the BFF's call is a few quick tries in a background task: if the runner is down
for that moment the bounce is recorded but never reaches the case, and no task would be raised.
``reconcile_bounces`` closes that gap from the record the BFF already made: every contact whose
bounce is on record and not cleared gives the same event, with the same key, to every case that
still waits on their invitation. The key is ``<Okta event id>:<case>``, so a bounce that was passed
on already is counted once, and running this again changes nothing.

Nothing here logs an address or a name: ids and counts only (ADR-0005).
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime

from mckesson_logging import get_logger

from app.identity import BouncedContact
from app.identity import current as current_identity
from app.repository.intake import IntakeRepository
from app.runtime.actions import ActionFactory
from app.runtime.inbox import Sessions
from app.runtime.intake import accept_event
from app.schemas import EventIn, Subject

log = get_logger(__name__)

INVITATION_BOUNCED_EVENT = "okta.invitation.bounced"
BATCH = 200  # contacts looked at in one pass


async def raise_bounce(
    repo: IntakeRepository,
    factory: ActionFactory,
    *,
    user_uid: uuid.UUID,
    okta_event_id: str,
    occurred_at: datetime,
    contact: BouncedContact | None = None,
) -> tuple[list[uuid.UUID], int]:
    """Give ``okta.invitation.bounced`` to every case that waits on this person's invitation (the
    cases, and how many events were new). The caller commits. ``contact``, when the caller has just
    read it from the user-service, saves a second call."""
    if contact is not None:
        sites, primary = contact.tenant_uids, contact.is_primary
    else:
        membership = await current_identity().membership(user_uid)
        sites = membership.tenant_uids if membership else ()
        primary = membership.is_primary if membership else False
    # a bounce is about the primary contact's invitation: another person's address is no case's
    cases = await repo.cases_awaiting_invitation(sites if primary else (), occurred_at)
    new = 0
    for case_uid in cases:
        accepted = await accept_event(
            repo,
            EventIn(
                event_type=INVITATION_BOUNCED_EVENT,
                dedupe_key=f"{okta_event_id}:{case_uid}",
                occurred_at=occurred_at,
                subject=Subject(onboarding_id=case_uid),
            ),
            factory,
            commit=False,
            description="Invitation email bounced",
            caller_kind="system",
        )
        new += 0 if accepted.duplicate else 1
    return cases, new


async def reconcile_bounces(sessions: Sessions, factory: ActionFactory) -> int:
    """Pass on every bounce that is on record and has not reached its cases. Returns how many
    events were new (0: nothing was missed).

    Every contact on record is looked at, a page at a time (a keyset on when they bounced and who
    they are), so a long list of contacts that no case waits on any more never hides a newer
    bounce. Each contact is its own savepoint: one whose events cannot be accepted (an event
    definition problem, a bad row) is logged and skipped, and the others are still passed on.
    """
    began = time.monotonic()
    new = 0
    contacts_seen = 0
    failed = 0
    async with sessions() as session:
        repo = IntakeRepository(session)
        after: tuple[datetime, uuid.UUID] | None = None
        while True:
            page = await current_identity().bounced_contacts(BATCH, after)
            for found in page:
                try:
                    async with session.begin_nested():
                        _, made = await raise_bounce(
                            repo,
                            factory,
                            user_uid=found.user_uid,
                            okta_event_id=found.okta_event_id,
                            occurred_at=found.bounced_at,
                            contact=found,
                        )
                except Exception:  # rolled back to its savepoint; the others go on
                    failed += 1
                    log.exception("bounce_reconcile_contact_failed", user_uid=str(found.user_uid))
                    continue
                new += made
            contacts_seen += len(page)
            await session.commit()
            if len(page) < BATCH:
                break
            after = (page[-1].bounced_at, page[-1].user_uid)
    if new or failed:
        log.info(
            "invitation_bounces_reconciled",
            contacts=contacts_seen,
            new=new,
            failed=failed,
            duration_ms=round((time.monotonic() - began) * 1000, 2),
        )
    return new


async def run_bounce_reconciler(
    sessions: Sessions, factory: ActionFactory, *, every_seconds: float, stop: asyncio.Event
) -> None:
    """Once at start (the runner may just have been restarted), then every ``every_seconds``, until
    ``stop`` is set. A failed pass is logged and the next one tries again."""
    log.info("bounce_reconciler_started", every_seconds=every_seconds)
    while not stop.is_set():
        try:
            await reconcile_bounces(sessions, factory)
        except Exception:
            log.exception("bounce_reconcile_failed")  # the database is unreachable, most likely
        try:
            await asyncio.wait_for(stop.wait(), every_seconds)
        except TimeoutError:
            pass
    log.info("bounce_reconciler_stopped")
