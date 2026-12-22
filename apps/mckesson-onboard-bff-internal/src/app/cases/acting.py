"""Who is acting on this request, for a case source that asks the workflow runner for them.

The runner reads tasks and accepts answers for a person: it needs their uid (`X-Actor-Uid`, whose
permissions it reads again) and the tenants they may see (`X-Tenant-Scope`). The routes already
know both; the `CaseSource` methods that list tasks do not take them, so `current_staff` sets them
here, in the request's own context, and the database source reads them. A request with no acting
person (a mock staff member, a test) has none, and the source then refuses rather than call as
someone else.
"""

from __future__ import annotations

import uuid
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class Acting:
    user_uid: uuid.UUID
    tenant_uids: frozenset[uuid.UUID]


_acting: ContextVar[Acting | None] = ContextVar("acting_staff", default=None)


def set_acting(user_uid: uuid.UUID, tenant_uids: frozenset[uuid.UUID]) -> None:
    _acting.set(Acting(user_uid, tenant_uids))


def acting() -> Acting | None:
    return _acting.get()
