"""The users who hold a role (internal or external, by the role's type): whom a person may pick for
a task (the owner of a case), and who may do a team's work.

The user-service owns users, roles and memberships (ADR-0008): this asks it (``GET /role-members``),
the runner reads no ``onboard.*`` table.
"""

from __future__ import annotations

import asyncio
import time
import uuid
import weakref
from dataclasses import dataclass

from mckesson_db.access import TenantScope

from app.identity import UserDirectory
from app.identity import current as current_identity

# ``holds`` asks who holds a role in a tenant set and looks the person up in the list. The list is
# kept for a few seconds for each (role, tenants), at most ``MAX_KEPT`` lists for each directory, so
# a burst of task completions does not download it each time; a role an administrator removes
# stops counting after at most ``HOLDS_SECONDS`` (``holds(..., fresh=True)`` skips the lists: the
# approval of a task uses it). Held weakly by directory, so a test's own stand-in never sees
# another's lists. One question at a time for each key: a burst on a cold key shares one call.
HOLDS_SECONDS = 15.0
MAX_KEPT = 128
_Key = tuple[str, tuple[uuid.UUID, ...] | None]
_kept: weakref.WeakKeyDictionary[object, dict[_Key, tuple[float, list[Staff]]]] = (
    weakref.WeakKeyDictionary()
)
_asking: weakref.WeakKeyDictionary[object, dict[_Key, asyncio.Future[list[Staff]]]] = (
    weakref.WeakKeyDictionary()
)


@dataclass(frozen=True)
class Staff:
    user_uid: uuid.UUID
    display_name: str
    role: str


class StaffRepository:
    def __init__(self, directory: UserDirectory | None = None) -> None:
        self._directory = directory

    @property
    def directory(self) -> UserDirectory:
        return self._directory if self._directory is not None else current_identity()

    async def with_role(self, role: str, scope: TenantScope | None = None) -> list[Staff]:
        """The active users of the role's own type (an internal role: staff; an external role: a
        customer contact) who hold the role in at least one tenant, by name. With a
        ``scope`` only those who belong to a tenant it allows (no tenants: nobody)."""
        if scope is not None and not scope.everything and not scope.tenant_uids:
            return []
        limit = scope is not None and not scope.everything
        tenants = sorted(scope.tenant_uids) if limit and scope else None
        members = await self.directory.role_members(role, tenants)
        return [Staff(m.user_uid, m.display_name, role) for m in members]

    async def holds(
        self,
        user_uid: uuid.UUID | None,
        role: str,
        scope: TenantScope | None = None,
        *,
        fresh: bool = False,
    ) -> bool:
        """Whether the user holds the role (in a tenant ``scope`` allows, when one is given).

        The list of members is kept for ``HOLDS_SECONDS``; ``fresh=True`` reads it again (use it
        where a person's right to act is decided, so a removed role stops counting at once)."""
        if user_uid is None:
            return False
        directory = self.directory
        if scope is not None and not scope.everything and not scope.tenant_uids:
            return False
        if fresh:
            found = await self.with_role(role, scope)
            return any(s.user_uid == user_uid for s in found)
        key = (
            role,
            None if scope is None or scope.everything else tuple(sorted(scope.tenant_uids)),
        )
        now = time.monotonic()
        kept = _kept.setdefault(directory, {})
        hit = kept.get(key)
        if hit is not None and hit[0] > now:
            return any(s.user_uid == user_uid for s in hit[1])
        for stale in [k for k, (until, _) in kept.items() if until <= now]:
            del kept[stale]
        members = await self._ask_once(directory, key, role, scope, kept)
        return any(s.user_uid == user_uid for s in members)

    async def _ask_once(
        self,
        directory: object,
        key: _Key,
        role: str,
        scope: TenantScope | None,
        kept: dict[_Key, tuple[float, list[Staff]]],
    ) -> list[Staff]:
        """One call to the user-service for a key, however many callers wait on it."""
        asking = _asking.setdefault(directory, {})
        pending = asking.get(key)
        if pending is not None:
            return await asyncio.shield(pending)
        future: asyncio.Future[list[Staff]] = asyncio.get_running_loop().create_future()
        asking[key] = future
        try:
            found = await self.with_role(role, scope)
        except asyncio.CancelledError:
            future.cancel()
            raise
        except Exception as exc:
            future.set_exception(exc)
            future.exception()  # read, so nobody's silence is reported as "never retrieved"
            raise
        finally:
            del asking[key]
        future.set_result(found)
        if len(kept) >= MAX_KEPT:
            kept.pop(next(iter(kept)))  # the oldest
        kept[key] = (time.monotonic() + HOLDS_SECONDS, found)
        return found
