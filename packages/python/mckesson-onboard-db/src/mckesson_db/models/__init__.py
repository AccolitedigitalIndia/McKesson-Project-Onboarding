"""Every model. Importing this package registers all tables on ``Base.metadata``."""

from mckesson_db.models.access import (
    AuthGroup,
    AuthGroupPermission,
    AuthPermission,
    UserGroup,
)
from mckesson_db.models.credential import UserCredential
from mckesson_db.models.job import InactiveUserReportItem, JobRun
from mckesson_db.models.okta_status_event import UserOktaStatusEvent
from mckesson_db.models.runtime import OnboardingCase, Task
from mckesson_db.models.session import UserSession
from mckesson_db.models.tenant import Tenant
from mckesson_db.models.user import User, UserAddonInfo
from mckesson_db.models.user_tenant import UserTenant

__all__ = [
    "AuthGroup",
    "AuthGroupPermission",
    "AuthPermission",
    "InactiveUserReportItem",
    "JobRun",
    "OnboardingCase",
    "Task",
    "Tenant",
    "User",
    "UserAddonInfo",
    "UserCredential",
    "UserGroup",
    "UserOktaStatusEvent",
    "UserSession",
    "UserTenant",
]
