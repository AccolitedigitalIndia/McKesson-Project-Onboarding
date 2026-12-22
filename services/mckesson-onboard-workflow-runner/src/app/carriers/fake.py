"""A carrier for tests: remembers what it was asked to schedule, and can fail on demand."""

from __future__ import annotations

from app.carriers import ScheduledTimer


class RecordingCarrier:
    def __init__(self) -> None:
        self.scheduled: list[ScheduledTimer] = []
        # raised by the next ``schedule`` call, once, then cleared
        self.fail_next: Exception | None = None

    async def schedule(self, timer: ScheduledTimer) -> None:
        if self.fail_next is not None:
            error, self.fail_next = self.fail_next, None
            raise error
        self.scheduled.append(timer)
