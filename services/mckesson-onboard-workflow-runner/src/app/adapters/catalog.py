"""What the catalog says about an operation: may it be repeated, and how long may it take.

``config.adapter_operation`` (the configurator-service owns it) holds ``idempotent`` and
``default_timeout`` per operation. The executor reads them for each call, so changing a row changes
the behaviour without a deploy. An operation with no row is treated as not repeatable, with no
timeout of its own (the executor's send timeout still applies): the safe side for a call that may
create something.
"""

from __future__ import annotations

from app.config_client import OperationPolicy
from app.config_client import current as current_catalog

__all__ = ["OperationPolicy", "load_policy"]


async def load_policy(operation_key: str) -> OperationPolicy:
    return await current_catalog().adapter_operation_policy(operation_key)
