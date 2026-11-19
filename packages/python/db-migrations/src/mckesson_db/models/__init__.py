"""Every model. Importing this package registers all tables on ``Base.metadata``."""

from mckesson_db.models.access import (
    AuthGroup,
    AuthGroupPermission,
    AuthPermission,
    UserPermission,
)
from mckesson_db.models.tenant import Tenant
from mckesson_db.models.user import User, UserAddonInfo

__all__ = [
    "AuthGroup",
    "AuthGroupPermission",
    "AuthPermission",
    "Tenant",
    "User",
    "UserAddonInfo",
    "UserPermission",
]
