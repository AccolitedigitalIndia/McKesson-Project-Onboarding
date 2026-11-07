"""Sample rules for demos and local runs. Loaded as approved version 1 when the table is empty."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .domain.catalog import Catalog
from .domain.format import parse_rule

SEED_DIR = Path(__file__).parent / "seed"


def seed_if_empty(session: Session, catalog: Catalog) -> int:
    if session.scalar(select(func.count()).select_from(m.Rule)):
        return 0
    n = 0
    for f in sorted(SEED_DIR.glob("*/*.md")):
        text = f.read_text(encoding="utf-8")
        parsed = parse_rule(text, catalog)
        try:
            effective = date.fromisoformat(parsed.effective or "")
        except ValueError:
            effective = date(2026, 1, 1)
        rule = m.Rule(
            id=parsed.id,
            name=parsed.name,
            description=parsed.one_line(),
            content=text,
            status="approved",
            kind=parsed.kind,
            created_by="seed",
        )
        rule.versions.append(
            m.RuleVersion(
                rule_id=parsed.id,
                version_num=parsed.version or 1,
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
                rule_id=parsed.id, action="seeded", actor="seed", details={"file": f.name}
            )
        )
        n += 1
    session.commit()
    return n
