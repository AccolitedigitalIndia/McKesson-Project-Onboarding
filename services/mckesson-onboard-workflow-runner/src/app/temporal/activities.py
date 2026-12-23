"""Activities: the work a workflow asks for. Phase 0 has only the one that proves the wiring."""

from __future__ import annotations

from temporalio import activity


@activity.defn
async def say_hello(name: str) -> str:
    return f"Hello, {name}"
