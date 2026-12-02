"""Sample rules for demos and local runs. Loaded as approved versions when the config schema has
no rules yet.

They are recorded as written by the system user (migration 0003) and approved by the reviewer
named in ONBOARD_RULES_SEED_REVIEWER_EMAIL: a version cannot be approved by its own author, so
seeding without a reviewer is skipped rather than guessed.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from pathlib import Path

from mckesson_db.constants import SYSTEM_USER_UID
from mckesson_db.models import ConfigRule
from mckesson_db.workflow_constants import VersionStatus
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .domain.catalog import Catalog
from .domain.format import parse_rule
from .store import audit_row, config_kind, new_expression, version_row
from .users import find_user_by_email

SEED_DIR = Path(__file__).parent / "seed"
log = logging.getLogger(__name__)


def seed_if_empty(session: Session, catalog: Catalog, reviewer_email: str | None) -> int:
    if session.scalar(select(func.count()).select_from(ConfigRule)):
        return 0
    if not reviewer_email:
        log.warning("sample rules not loaded: ONBOARD_RULES_SEED_REVIEWER_EMAIL is not set")
        return 0
    reviewer = find_user_by_email(session, reviewer_email)
    if reviewer is None:
        log.warning("sample rules not loaded: the seed reviewer is not an active user")
        return 0
    n = 0
    for f in sorted(SEED_DIR.glob("*/*.md")):
        text = f.read_text(encoding="utf-8")
        parsed = parse_rule(text, catalog)
        try:
            effective = date.fromisoformat(parsed.effective or "")
        except ValueError:
            effective = date(2026, 1, 1)
        rule = ConfigRule(
            rule_key=parsed.id,
            name=parsed.name,
            description=parsed.one_line(),
            kind=config_kind(parsed.kind),
            owner_function=parsed.owner or "unassigned",
            created_by=SYSTEM_USER_UID,
            updated_by=SYSTEM_USER_UID,
        )
        version = version_row(
            new_expression(
                text,
                parsed.kind,
                effective_date=effective.isoformat(),
                approval_comment="Sample data",
            ),
            version_no=parsed.version or 1,
            status=VersionStatus.APPROVED,
            actor_uid=SYSTEM_USER_UID,
        )
        version.approved_by = reviewer.uid
        version.approved_at = datetime.now(UTC)
        session.add(rule)
        session.flush()  # the rule's uid is needed by its version
        version.rule_uid = rule.uid
        session.add(version)
        session.add(audit_row(SYSTEM_USER_UID, "seeded", parsed.id, rule.uid, file=f.name))
        n += 1
    session.commit()
    return n
