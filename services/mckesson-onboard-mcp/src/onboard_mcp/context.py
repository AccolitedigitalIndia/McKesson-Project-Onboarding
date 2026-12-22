"""Who is calling, and the check that the MCP client may call at all.

Two separate things:

* `BearerAuthMiddleware`: the MCP client must present `Authorization: Bearer <credential>`,
  compared in constant time. Deployed, each credential (`ONBOARD_MCP_CLIENT_TOKENS`) belongs to one
  person and BINDS the actor: whoever holds it acts as that person and cannot name another. A local
  server may use one shared secret (`ONBOARD_MCP_CLIENT_TOKEN`), which only proves an allowed
  client.
* `ActorMiddleware`: for a shared secret (or none, locally) the person the changes are made as comes
  from `X-Actor-Uid`; a credential-bound actor is never overridden by it. The uid is forwarded to
  onboard-rules, which looks the person up and reads their permissions from the database. There is
  no role: a client can no longer say "I am a reviewer".

Tools only ask `current_actor()`.
"""

from __future__ import annotations

import hmac
import json
import uuid
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from mckesson_logging import get_logger

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Receive, Scope, Send

log = get_logger(__name__)

PUBLIC_PATHS = frozenset({"/health"})
MAX_BODY_BYTES = 1_000_000  # a tool call is a rule file at most; refuse anything bigger


@dataclass(frozen=True)
class Actor:
    uid: uuid.UUID


_current: ContextVar[Actor | None] = ContextVar("onboard_mcp_actor", default=None)


def current_actor() -> Actor | None:
    return _current.get()


async def _respond(send: Send, status: int, code: str, message: str, *, www: bool = False) -> None:
    body = json.dumps({"error": {"code": code, "message": message}}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    if www:
        headers.append((b"www-authenticate", b"Bearer"))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class BearerAuthMiddleware:
    """Pure ASGI: every request but /health must carry a credential. A per-person credential binds
    the actor; a shared secret (local only) does not. No credential configured (allowed only
    locally, see config) turns the check off."""

    def __init__(
        self, app: ASGIApp, token: str = "", tokens: Mapping[str, uuid.UUID] | None = None
    ):
        self.app, self.token, self.tokens = app, token, dict(tokens or {})

    def _who(self, presented: bytes) -> tuple[bool, uuid.UUID | None]:
        """Whether the credential is valid and, if it is a person's, who. Every key is compared, so
        the time taken does not say which one matched."""
        found: uuid.UUID | None = None
        ok = bool(self.token) and hmac.compare_digest(presented, self.token.encode())
        for credential, uid in self.tokens.items():
            if hmac.compare_digest(presented, credential.encode()):
                ok, found = True, uid
        return ok, found

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or not (self.token or self.tokens)
            or scope["path"] in PUBLIC_PATHS
        ):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        scheme, _, presented = headers.get("authorization", "").partition(" ")
        ok, bound = (
            self._who(presented.strip().encode()) if scheme.lower() == "bearer" else (False, None)
        )
        if not ok:
            log.info(
                "auth_refused",
                category="security",
                outcome="denied",
                reason="client_token_invalid",
                path=scope["path"],
            )
            await _respond(send, 401, "unauthorized", "A valid bearer token is required.", www=True)
            return
        if bound is None:
            await self.app(scope, receive, send)
            return
        token = _current.set(Actor(bound))
        try:
            await self.app(scope, receive, send)
        finally:
            _current.reset(token)


class BodyLimitMiddleware:
    """Pure ASGI: a request body over `limit` bytes is a 413 (declared or actually streamed)."""

    def __init__(self, app: ASGIApp, limit: int = MAX_BODY_BYTES):
        self.app, self.limit = app, limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length", b"0")
        if declared.isdigit() and int(declared) > self.limit:
            await self._refuse(scope, send)
            return
        seen = 0

        async def limited() -> dict:  # type: ignore[type-arg]
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > self.limit:
                    raise _TooLarge
            return message  # type: ignore[no-any-return]

        try:
            await self.app(scope, limited, send)
        except _TooLarge:
            await self._refuse(scope, send)

    async def _refuse(self, scope: Scope, send: Send) -> None:
        log.warning("request_refused", reason="body_too_large", path=scope["path"])
        await _respond(send, 413, "payload_too_large", "The request body is too large.")


class _TooLarge(Exception):
    pass


class ActorMiddleware:
    """Pure ASGI middleware: puts the caller's user uid where tools can read it. A header that is
    not a uid is a 400 (never silently ignored)."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        raw = headers.get("x-actor-uid", "").strip()
        token = None
        if _current.get() is not None:
            raw = ""  # bound to the person who holds the credential: a header cannot change it
        if raw:
            try:
                token = _current.set(Actor(uuid.UUID(raw)))
            except ValueError:
                await _respond(send, 400, "bad_request", "X-Actor-Uid must be a user id.")
                return
        try:
            await self.app(scope, receive, send)
        finally:
            if token is not None:
                _current.reset(token)
