"""The names shared by whoever sends a signal and whoever receives it."""

from __future__ import annotations

# The Postgres NOTIFY channel that says "look at the inbox". The listener sends it when it stores an
# event, and the controller sends it again when events are still waiting after an evaluation. The
# message is only a hint (an inbox uid, or case:<uid>): the receiver never reads it, it scans the
# inbox table. So a lost or duplicated signal costs a delay at most, never an event.
INBOX_CHANNEL = "workflow_inbox"

# The channel that says "look at the outbox": the controller sends it, in the transaction that
# queued actions, so it is delivered at commit. Same rules as the inbox channel: a hint only; the
# executor scans the table, and also on a timer (which is what finds a failed row whose backoff
# has passed).
OUTBOX_CHANNEL = "workflow_outbox"
