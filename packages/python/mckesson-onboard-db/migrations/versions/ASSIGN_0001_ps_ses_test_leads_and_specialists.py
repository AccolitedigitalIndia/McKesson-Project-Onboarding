# ruff: noqa: E501
"""Database migration (Alembic), not a test: one Onboarding Team Lead and one Onboarding Specialist
for the Provider Solutions tenant and for the SES tenant, so the case-owner pool rule can be tried
in every environment that has test users (dev, QA and a local database).

The rule (code: ``access.owner_pool_tenants`` in the shared db package, the same everywhere):

* a Provider Solutions Team Lead assigns a case to a specialist of the Provider Solutions tenant;
* an SES Team Lead assigns a case to a specialist of the SES tenant;
* a McKesson Team Lead assigns a case to a specialist of the case's tenant or of the McKesson tenant.

The McKesson Team Lead and Specialist already exist (``PWLOGIN_0004``). This revision adds
``ps_onb_tl``, ``ps_onb_spec``, ``ses_onb_tl`` and ``ses_onb_spec`` (``@mck.com``), with the shared
test password's hash of ``PWLOGIN_0004``. It runs under the same gate (dev, QA, and local only on a
local database host; ``PWLOGIN_SEED=off`` skips it) and re-running is safe (an existing user is left
as it is). The downgrade deletes only these users, and only while their password is still the seeded one.

Revision ID: ASSIGN_0001
Revises: VIS_0001
"""

import importlib.util
import logging
import os
from pathlib import Path
from types import ModuleType

from alembic import op

revision = "ASSIGN_0001"
down_revision = "VIS_0001"
branch_labels = None
depends_on = None

_log = logging.getLogger("alembic.runtime.migration")

_PWLOGIN_FILE = Path(__file__).with_name("PWLOGIN_0004_role_test_users.py")

# (email, display name, role, tenant code)
USERS: tuple[tuple[str, str, str, str], ...] = (
    ("ps_onb_tl@mck.com", "Provider Solutions Onboarding Team Lead", "onboarding.team_lead", "PS"),
    ("ps_onb_spec@mck.com", "Provider Solutions Onboarding Specialist", "onboarding.specialist", "PS"),
    ("ses_onb_tl@mck.com", "SES Onboarding Team Lead", "onboarding.team_lead", "SES"),
    ("ses_onb_spec@mck.com", "SES Onboarding Specialist", "onboarding.specialist", "SES"),
)  # fmt: skip


def _pwlogin() -> ModuleType:
    """PWLOGIN_0004 loaded by path (the same gate, hash and ``provision``/``remove``)."""
    spec = importlib.util.spec_from_file_location("pwlogin_0004_seed", _PWLOGIN_FILE)
    if spec is None or spec.loader is None:
        raise RuntimeError("PWLOGIN_0004 cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def upgrade() -> None:
    base = _pwlogin()
    if not base.runs_here(host=base._host_if_local()):
        _log.warning("migration_skipped_environment_or_host: ASSIGN_0001 upgrade does nothing here")
        return
    if (os.environ.get("PWLOGIN_SEED") or "").strip().lower() == "off":
        _log.warning("assign_test_users_skipped: PWLOGIN_SEED=off")
        return
    created = base.provision(op.get_bind(), USERS, base.PASSWORD_HASH)
    _log.info("assign_test_users_provisioned: created=%d listed=%d", created, len(USERS))


def downgrade() -> None:
    base = _pwlogin()
    if not base.runs_here(host=base._host_if_local()):
        _log.warning("migration_skipped_environment_or_host: ASSIGN_0001 downgrade does nothing here")
        return
    base.remove(op.get_bind(), USERS, base.PASSWORD_HASH)
