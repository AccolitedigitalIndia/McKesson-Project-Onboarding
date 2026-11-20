"""Engine and session factories with production-safe defaults.

Services build their engine here so every one of them gets the same protections: connections are
checked before use, recycled before the server or a proxy drops them, and a runaway query or an
abandoned transaction is cut off by PostgreSQL itself. Bound parameters are never written to logs
(they hold emails and names).
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine as _create_async_engine

from mckesson_db.settings import (
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    DEFAULT_IDLE_IN_TRANSACTION_TIMEOUT_MS,
    DEFAULT_MAX_OVERFLOW,
    DEFAULT_POOL_RECYCLE_SECONDS,
    DEFAULT_POOL_SIZE,
    DEFAULT_POOL_TIMEOUT_SECONDS,
    DEFAULT_STATEMENT_TIMEOUT_MS,
    DbSettings,
)

_POSTGRES_SCHEMES = {"postgres", "postgresql", "postgresql+asyncpg"}

# libpq connection parameters the asyncpg driver cannot take from a URL. SQLAlchemy would hand them
# to asyncpg as keyword arguments and fail at connect time with a bare TypeError, which is a poor
# message to meet inside a migrate Job, so they are rejected here with an explanation.
_LIBPQ_ONLY_PARAMETERS = frozenset(
    {
        "channel_binding",
        "connect_timeout",
        "gssencmode",
        "options",
        "sslcert",
        "sslcrl",
        "sslkey",
        "sslrootcert",
    }
)


def normalize_url(raw: str) -> str:
    """Turn a libpq-style URL into the form SQLAlchemy's asyncpg driver expects.

    ``postgres://`` and ``postgresql://`` become ``postgresql+asyncpg://``, and ``sslmode=`` becomes
    ``ssl=`` (asyncpg's name for it), so a URL copied from the Azure portal works unchanged. Any
    other URL is returned as it is.

    Raises ``ValueError`` for a PostgreSQL URL that cannot work with asyncpg: it sets both ``ssl``
    and ``sslmode``, or it uses a libpq-only parameter (the message names it).
    """
    raw = raw.strip()
    parts = urlsplit(raw)
    if parts.scheme not in _POSTGRES_SCHEMES:
        return raw
    query = parse_qsl(parts.query, keep_blank_values=True)
    keys = {key for key, _ in query}
    unsupported = sorted(keys & _LIBPQ_ONLY_PARAMETERS)
    if unsupported:
        raise ValueError(
            f"The database URL uses {', '.join(unsupported)}, which the asyncpg driver does not "
            "accept in a URL. Remove it, or pass it through the engine's connect_args."
        )
    if {"ssl", "sslmode"} <= keys:
        raise ValueError("The database URL sets both ssl and sslmode; use one of them.")
    query = [("ssl" if key == "sslmode" else key, value) for key, value in query]
    return urlunsplit(
        ("postgresql+asyncpg", parts.netloc, parts.path, urlencode(query), parts.fragment)
    )


def create_db_engine(
    url: str,
    *,
    application_name: str,
    pool_size: int = DEFAULT_POOL_SIZE,
    max_overflow: int = DEFAULT_MAX_OVERFLOW,
    pool_timeout_seconds: float = DEFAULT_POOL_TIMEOUT_SECONDS,
    pool_recycle_seconds: int = DEFAULT_POOL_RECYCLE_SECONDS,
    connect_timeout_seconds: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
    statement_timeout_ms: int | None = DEFAULT_STATEMENT_TIMEOUT_MS,
    idle_in_transaction_timeout_ms: int | None = DEFAULT_IDLE_IN_TRANSACTION_TIMEOUT_MS,
) -> AsyncEngine:
    """An async engine for ``url`` (any PostgreSQL URL; see ``normalize_url``).

    ``application_name`` shows up in ``pg_stat_activity`` so a slow query can be traced to its
    service. Nothing connects until the first query.

    Two timeouts are enforced by the server itself:

    * ``statement_timeout_ms`` aborts a statement that runs too long.
    * ``idle_in_transaction_timeout_ms`` ends a session that opened a transaction and went quiet,
      so a leaked connection does not hold its locks. It also ends a request that keeps a
      transaction open while waiting on something slow (an LLM call, say): release the session
      first, or raise the value for that service.

    For each, 0 disables it and ``None`` leaves the server's own setting alone. Pass ``None`` when
    connecting through a pooler in transaction mode (PgBouncer, including Azure's built-in one on
    port 6432): it rejects startup parameters it does not know unless it is configured with
    ``ignore_startup_parameters``, and then set the timeouts on the database role instead.
    """
    server_settings = {"application_name": application_name}
    if statement_timeout_ms is not None:
        server_settings["statement_timeout"] = str(statement_timeout_ms)
    if idle_in_transaction_timeout_ms is not None:
        server_settings["idle_in_transaction_session_timeout"] = str(idle_in_transaction_timeout_ms)
    return _create_async_engine(
        normalize_url(url),
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=pool_timeout_seconds,
        pool_recycle=pool_recycle_seconds,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"timeout": connect_timeout_seconds, "server_settings": server_settings},
    )


def create_db_engine_from_env(url: str, *, application_name: str) -> AsyncEngine:
    """``create_db_engine`` with the pool and timeouts read from the ``DB_*`` variables.

    See ``mckesson_db.settings`` for the variables. Raises ``DbSettingsError`` for a bad value,
    so call it (or ``DbSettings.from_env``) at startup. ``application_name`` is the service's
    name; ``DB_APPLICATION_NAME`` overrides it.
    """
    settings = DbSettings.from_env(application_name=application_name)
    return create_db_engine(url, **settings.engine_kwargs())


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Sessions that keep loaded attributes after commit.

    ``expire_on_commit=False`` is the async-safe choice: an expired attribute would be reloaded
    lazily, which an async session cannot do implicitly.
    """
    return async_sessionmaker(engine, expire_on_commit=False)
