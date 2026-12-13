"""The database: SQLAlchemy models (this package) and Alembic migrations (``migrations/``).

Typical use in a service::

    from mckesson_db import create_db_engine, create_session_factory
    from mckesson_db.models import User

    engine = create_db_engine(database_url, application_name="bff-internal")
    sessions = create_session_factory(engine)
"""

from mckesson_db.base import Base
from mckesson_db.constants import (
    INTERNAL_TENANT_UID,
    PROVIDER_SOLUTIONS_TENANT_UID,
    SCHEMA,
    SES_TENANT_UID,
    SUPER_TENANT_UID,
    UNASSIGNED_TENANT_UID,
)
from mckesson_db.engine import (
    create_db_engine,
    create_db_engine_from_env,
    create_session_factory,
    normalize_url,
)
from mckesson_db.settings import DbSettings, DbSettingsError

__all__ = [
    "Base",
    "INTERNAL_TENANT_UID",
    "PROVIDER_SOLUTIONS_TENANT_UID",
    "SES_TENANT_UID",
    "SUPER_TENANT_UID",
    "UNASSIGNED_TENANT_UID",
    "SCHEMA",
    "DbSettings",
    "DbSettingsError",
    "create_db_engine",
    "create_db_engine_from_env",
    "create_session_factory",
    "normalize_url",
]
