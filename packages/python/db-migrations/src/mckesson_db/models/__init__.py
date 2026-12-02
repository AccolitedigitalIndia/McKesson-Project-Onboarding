"""Every model. Importing this package registers all tables on ``Base.metadata``."""

from mckesson_db.models.access import (
    AuthGroup,
    AuthGroupPermission,
    AuthPermission,
    UserGroup,
)
from mckesson_db.models.config_rules import ConfigChangeLog, ConfigRule, ConfigRuleVersion
from mckesson_db.models.session import UserSession
from mckesson_db.models.tenant import Tenant
from mckesson_db.models.user import User, UserAddonInfo
from mckesson_db.models.user_tenant import UserTenant

__all__ = [
    "ConfigChangeLog",
    "ConfigRule",
    "ConfigRuleVersion",
    "AuthGroup",
    "AuthGroupPermission",
    "AuthPermission",
    "Tenant",
    "User",
    "UserAddonInfo",
    "UserGroup",
    "UserSession",
    "UserTenant",
]
