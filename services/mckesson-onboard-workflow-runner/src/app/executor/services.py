"""What the senders may use besides the database: the adapters, and the event door.

Built once by the app and handed to the executor, so a sender never reaches for a global and a test
can give it a factory of its own.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from app.adapters.factory import AdapterFactory
from app.carriers import NullCarrier, TimerCarrier
from app.clients.onboarding_settings import OnboardingSettingsSource
from app.invitation_client import InvitationClient
from app.runtime.actions import ActionFactory, default_factory


@dataclass
class ExecutorServices:
    # The operations a ``call_adapter`` row can name. Empty: every such row waits.
    adapters: AdapterFactory = field(default_factory=AdapterFactory)
    # The prerequisite actions an event raised by a sender runs (``accept_event``).
    event_actions: ActionFactory = field(default_factory=default_factory)
    # Holds a scheduled event until it is due (``schedule_event``). The default arranges nothing:
    # the polling scheduler delivers the saved row.
    timers: TimerCarrier = field(default_factory=NullCarrier)
    # The invitation service, for ``invite_user``. None: the invitation is the mock (or, in manual
    # mode, a task for a person).
    invitations: InvitationClient | None = None
    # ``manual`` mode: the system answers the invitation itself instead of raising a task for a
    # person (``INVITATION_AUTO_APPROVE``, development and QA only).
    auto_approve_invitation: bool = False
    # The onboarding settings (lookup timeout, tries and wait per source; the notification
    # mappings).
    # None: no settings are read, the environment's lookup timeout and two tries apply.
    settings_source: OnboardingSettingsSource | None = None
    # What the executor allows one send (``EXECUTOR_SEND_TIMEOUT_SECONDS``): a lookup setting is cut
    # down to fit it (``app.onboarding_settings_overlay.lookup_plan``).
    send_timeout_seconds: float = 150.0
    # The wait between two tries of a lookup; a test replaces it.
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
