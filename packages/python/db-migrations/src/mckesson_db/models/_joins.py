"""The join conditions of the relationships built on the composite foreign keys.

Each relationship's foreign key is the uid alone; the type column is an ordinary join condition.
SQLAlchemy therefore never copies a type from one row to the other when it flushes: a user whose
type does not match its tenant (or Okta details, or grants) reaches the database and is rejected
by the composite foreign key there, instead of being silently rewritten to match.
"""

TENANT_USERS = "and_(Tenant.uid == foreign(User.tenant_uid), Tenant.tenant_type == User.user_type)"

USER_ADDON_INFO = (
    "and_(User.uid == foreign(UserAddonInfo.user_uid), User.user_type == UserAddonInfo.user_type)"
)

USER_PERMISSIONS = (
    "and_(User.uid == foreign(UserPermission.user_uid), User.user_type == UserPermission.user_type)"
)
