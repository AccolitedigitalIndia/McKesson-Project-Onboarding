"""Who is calling. The HTTP caller sends X-Actor / X-Actor-Role; we forward them to the rule
service, which enforces authorship and reviewer rules.

PLACEHOLDER AUTH: swap this for a validated token (from Cowork / the identity provider) when
real authentication exists. Tools only ask `current_actor()`, so nothing else changes.
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Receive, Scope, Send


@dataclass(frozen=True)
class Actor:
    name: str
    role: str = "author"


_current: ContextVar[Actor | None] = ContextVar("onboard_mcp_actor", default=None)


def current_actor() -> Actor | None:
    return _current.get()


class ActorMiddleware:
    """Pure ASGI middleware: puts the caller's identity where tools can read it."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        name = headers.get("x-actor", "").strip()
        token = None
        if name:
            role = headers.get("x-actor-role", "").strip().lower() or "author"
            token = _current.set(Actor(name, role))
        try:
            await self.app(scope, receive, send)
        finally:
            if token is not None:
                _current.reset(token)
