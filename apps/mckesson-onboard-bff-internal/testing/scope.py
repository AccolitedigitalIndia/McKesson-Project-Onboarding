"""A scope that sees every tenant, for tests that read a case source directly."""

from __future__ import annotations

from mckesson_db.access import TenantScope

EVERYTHING = TenantScope(everything=True, tenant_uids=frozenset())
