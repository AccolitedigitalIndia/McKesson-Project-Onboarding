"""Sample rules for demos and local runs.

Loaded as approved version 1 when the config tables are empty.

Each sample is approved by an internal user who is not the system user (the database refuses an
approval whose approver and author are the same account). If there is no such user, loading fails
with a message saying what to add.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from pathlib import Path

from mckesson_db.constants import SYSTEM_USER_UID
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import models as m
from .domain.catalog import Catalog
from .domain.format import parse_rule
from .service import (
    CONFIG_KIND,
    add_audit,
    count_rules,
    expression_of,
    rule_key,
)

SEED_DIR = Path(__file__).parent / "seed"


def _approver_uid(session: Session) -> uuid.UUID:
    row = session.execute(
        text(
            "SELECT uid FROM onboard.\"user\" WHERE status = 'active' AND user_type = 'internal' "
            "AND uid <> :system ORDER BY uid LIMIT 1"
        ),
        # hex form: accepted by PostgreSQL's uuid type and by the SQLite test tables
        {"system": SYSTEM_USER_UID.hex},
    ).first()
    if row is None:
        raise RuntimeError(
            "No active internal user other than the system user exists in onboard.user, so the "
            "sample rules cannot be approved. Add one, or run "
            "services/mckesson-onboard-workflow-worker/itests/db/005_dev_users.sql, or set "
            "SEED_ON_START=false."
        )
    return uuid.UUID(str(row[0]))


def seed_if_empty(session: Session, catalog: Catalog) -> int:
    if count_rules(session):
        return 0
    approver = _approver_uid(session)
    n = 0
    for f in sorted(SEED_DIR.glob("*/*.md")):
        text_ = f.read_text(encoding="utf-8")
        parsed = parse_rule(text_, catalog)
        try:
            effective = date.fromisoformat(parsed.effective or "").isoformat()
        except ValueError:
            effective = "2026-01-01"
        system = SYSTEM_USER_UID
        rule = m.Rule(
            rule_key=rule_key(parsed.id),
            name=parsed.name,
            kind=CONFIG_KIND[parsed.kind],
            owner_function=parsed.owner or "onboarding",
            description=parsed.one_line(),
            created_by=system,
            updated_by=system,
        )
        session.add(rule)
        session.flush()
        session.add(
            m.RuleVersion(
                rule_uid=rule.uid,
                version_no=parsed.version or 1,
                status="approved",
                created_by=system,
                updated_by=approver,
                approved_by=approver,
                approved_at=datetime.now(UTC),
                expression=expression_of(
                    text_,
                    parsed,
                    state="approved",
                    author="seed",
                    approver="seed",
                    effective=effective,
                    comment="Sample data",
                ),
            )
        )
        add_audit(
            session,
            parsed.id,
            "seeded",
            "seed",
            system,
            file=f.name,
        )
        n += 1
    session.commit()
    return n
