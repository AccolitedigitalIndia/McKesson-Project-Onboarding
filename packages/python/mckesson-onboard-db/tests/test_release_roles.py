"""Every role a workflow release names is a real role (review DB-3).

``runtime.task.for_role`` is free text with no foreign key, and a task addressed to a role nobody
holds is seen by nobody but the full-view roles. The releases (migrations/releases/*/*.sql) write
the role into the ``params`` of ``create_task`` actions as JSON text, so a typo only shows at run
time. This reads every release and checks each role key against the roles the database has
(the permission matrix plus the department team leads), the roles that exist only as a label
(``simulated_systems``) and the keys that were renamed later (a published version cannot change; the
engine makes its tasks for the current key, ``RENAMED_ROLES`` in ``workflow_engine.actions``).
No database needed.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from mckesson_db.departments import DEPARTMENTS, team_lead_role
from mckesson_db.permission_matrix import ROLES

RELEASES = Path(__file__).resolve().parents[1] / "migrations" / "releases"

# Roles that exist in the database: the matrix, and the department team leads TASK_0001 added.
KNOWN_ROLES = frozenset(ROLES) | {team_lead_role(d) for d in DEPARTMENTS}
# A label for tasks that stand in for an outside system (adapters/base.py ADAPTER_ROLE).
# external.* are customer-contact roles made by WFV22_0001 and WF24_0001 (not in the staff matrix).
LABEL_ROLES = frozenset(
    {
        "simulated_systems",
        "external.accounts_payable",
        "external.licensing_compliance",
        "external.business_operations",
        "external.credit_signatory",
        "external.gpo_signatory",
    }
)
# Keys a published version still names after the role was renamed (ROLE_0004).
RENAMED_KEYS = frozenset({"sales.account_manager"})

_KEYS = ("role", "assign_round_robin", "auto_assign_owner", "owner_role")
_PATTERN = re.compile(r'"({})"\s*:\s*"([^"]*)"'.format("|".join(_KEYS)))


def _release_files() -> list[Path]:
    return sorted(RELEASES.glob("*/*.sql"))


def test_the_releases_are_found() -> None:
    assert len(list(RELEASES.glob("*/100_workflow_v2.sql"))) >= 4


@pytest.mark.parametrize("path", _release_files(), ids=lambda p: f"{p.parent.name}/{p.name}")
def test_every_role_in_a_release_exists(path: Path) -> None:
    allowed = KNOWN_ROLES | LABEL_ROLES | RENAMED_KEYS
    named = {(key, role) for key, role in _PATTERN.findall(path.read_text(encoding="utf-8"))}
    unknown = sorted(f"{key}={role!r}" for key, role in named if role not in allowed)
    assert not unknown, f"{path.name} names roles the database does not have: {unknown}"


def test_a_misspelt_role_would_be_caught() -> None:
    sample = '{"title": "x", "role": "mdm.specialst", "user_type": "internal"}'
    named = {role for _, role in _PATTERN.findall(sample)}
    assert named == {"mdm.specialst"}
    assert not named <= (KNOWN_ROLES | LABEL_ROLES | RENAMED_KEYS)
