"""The db-mode fixtures for test_authz_db and test_db_mode_end_to_end.

The fixtures and helpers themselves (FakeOkta, the backend wiring, users, ...) have ONE source:
packages/python/mckesson-onboard-session-login/support/login_support.py, on this suite's pytest
`pythonpath`. This module only points them at the BFF's own database engine.
"""

from __future__ import annotations

from app.db.engine import dispose_engine, get_engine, get_sessionmaker
from login_support import (
    ISSUER,
    FakeOkta,
    _settings,
    _user,
    backend,
    db,
    migrated,
    okta,
    pytestmark,
    rsa_key,
    signing,
    use_engine,
)

use_engine(get_engine, get_sessionmaker, dispose_engine)

__all__ = [
    "ISSUER",
    "FakeOkta",
    "_settings",
    "_user",
    "backend",
    "db",
    "migrated",
    "okta",
    "pytestmark",
    "rsa_key",
    "signing",
]
