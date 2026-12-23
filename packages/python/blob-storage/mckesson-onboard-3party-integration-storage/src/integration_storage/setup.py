"""One call that turns the archive on for a service.

    config, archive = start_integration_archive_from_env()   # in start-up; archive is None when off
    transport = HttpTransport(http, adapter="npi", audit=config, sink=archive)
    ...
    if archive is not None:
        await archive.aclose()                                # in shutdown

The settings are ``INTEGRATION_AUDIT_*`` (``integration_core.AuditConfig``). Off unless
``INTEGRATION_AUDIT_ENABLED=true``; when on, ``INTEGRATION_AUDIT_ACCOUNT_URL`` is required and a bad
value raises ``ValueError`` at start-up. Call it from inside the running event loop.
"""

from __future__ import annotations

from collections.abc import Mapping

from integration_core import AuditConfig

from integration_storage.sink import BlobExchangeSink


def start_integration_archive_from_env(
    env: Mapping[str, str] | None = None,
) -> tuple[AuditConfig, BlobExchangeSink | None]:
    """The audit settings, and the running sink when the audit is enabled (else None)."""
    config = AuditConfig.from_env(env)
    if not config.enabled:
        return config, None
    sink = BlobExchangeSink(config)
    sink.start()
    return config, sink
