"""Generic executor for third-party REST services, with an archive of every exchange.

    from thirdparty_client import ThirdPartyExecutor, ThirdPartyService

    executor = ThirdPartyExecutor(sink=handle.sink)
    result = await executor.execute(ThirdPartyService.NPI_LOOKUP, {"npi": "1467949560"})

See the README for the archive settings and the spec in docs/superpowers/specs.
"""

from thirdparty_client.archive import ExchangeSink
from thirdparty_client.archive_setup import ArchiveHandle, start_archive_from_env
from thirdparty_client.errors import (
    ArchiveConfigError,
    ContextError,
    ThirdPartyConfigError,
    ThirdPartyError,
    ThirdPartyResponseTooLarge,
    ThirdPartyUnavailable,
)
from thirdparty_client.executor import ThirdPartyExecutor, ThirdPartyResult
from thirdparty_client.secrets import EnvSecretReader, SecretReader
from thirdparty_client.services import (
    SERVICES,
    AuthType,
    RetryPolicy,
    ServiceConfig,
    ThirdPartyService,
)
from thirdparty_client.sinks import LocalFileSink, MemorySink

__all__ = [
    "SERVICES",
    "ArchiveConfigError",
    "ArchiveHandle",
    "AuthType",
    "ContextError",
    "EnvSecretReader",
    "ExchangeSink",
    "LocalFileSink",
    "MemorySink",
    "RetryPolicy",
    "SecretReader",
    "ServiceConfig",
    "ThirdPartyConfigError",
    "ThirdPartyError",
    "ThirdPartyExecutor",
    "ThirdPartyResponseTooLarge",
    "ThirdPartyResult",
    "ThirdPartyService",
    "ThirdPartyUnavailable",
    "start_archive_from_env",
]
