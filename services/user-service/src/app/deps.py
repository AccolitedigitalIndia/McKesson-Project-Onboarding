from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Header


def get_actor_uid(x_actor_uid: Annotated[uuid.UUID | None, Header()] = None) -> uuid.UUID | None:
    """Who is making the change, for created_by / updated_by.

    Attribution only, not authentication: the service is internal-only and never exposed. Absent
    means NULL. To be replaced by the caller's real identity when authentication is added.
    """
    return x_actor_uid
