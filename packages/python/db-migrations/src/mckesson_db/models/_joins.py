"""The join conditions of the relationships built on the composite foreign keys.

Each relationship's foreign key is the uid alone; the type column is an ordinary join condition.
SQLAlchemy therefore never copies a type from one row to the other when it flushes: a user whose
type does not match its Okta details (or role assignments) reaches the database and is rejected
by the composite foreign key there, instead of being silently rewritten to match.
"""

USER_ADDON_INFO = (
    "and_(User.uid == foreign(UserAddonInfo.user_uid), User.user_type == UserAddonInfo.user_type)"
)

USER_GROUPS = (
    "and_(User.uid == foreign(UserGroup.user_uid), User.user_type == UserGroup.user_type)"
)
