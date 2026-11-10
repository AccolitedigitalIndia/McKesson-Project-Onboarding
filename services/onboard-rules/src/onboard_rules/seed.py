"""Sample rules for demos and local runs. Loaded as approved version 1 when the table is empty."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from rule_schema import parse_rule
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .service import one_line

SEED_DIR = Path(__file__).parent / "seed"


def seed_if_empty(session: Session) -> int:
    if session.scalar(select(func.count()).select_from(m.Rule)):
        return 0
    n = 0
    for f in sorted(SEED_DIR.glob("*/*.md")):
        text = f.read_text(encoding="utf-8")
        parsed = parse_rule(text)
        try:
            effective = date.fromisoformat(parsed.metadata.effective or "")
        except ValueError:
            effective = date(2026, 1, 1)
        rule = m.Rule(
            id=parsed.metadata.id,
            name=parsed.metadata.name,
            description=one_line(parsed),
            content=text,
            status="approved",
            kind=parsed.metadata.kind,
            created_by="seed",
        )
        rule.versions.append(
            m.RuleVersion(
                rule_id=parsed.metadata.id,
                version_num=parsed.metadata.version,
                effective_date=effective,
                content=text,
                created_by="seed",
                approved_by="seed",
                comment="Sample data",
            )
        )
        session.add(rule)
        session.add(
            m.RuleAuditLog(
                rule_id=parsed.metadata.id, action="seeded", actor="seed", details={"file": f.name}
            )
        )
        n += 1
    session.commit()
    return n
