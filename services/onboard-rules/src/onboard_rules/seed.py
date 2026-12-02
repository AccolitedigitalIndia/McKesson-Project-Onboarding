"""Sample rules for demos and local runs. Loaded as approved version 1 when the table is empty.

Seeded versions have no approval row (approval_id is NULL): they are sample data, not a
reviewed change.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .domain.catalog import Catalog
from .domain.format import parse_rule
from .service import parsed_to_json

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
            id=m.new_id(),
            rule_code=parsed.id,
            status=m.APPROVED,
            content=text,
            name=parsed.name,
            description=parsed.one_line(),
            kind=parsed.kind,
            owner=parsed.owner,
            is_copy=parsed.is_copy,
            source=parsed.source,
            source_version=parsed.source_version,
        )
        rule.versions.append(
            m.RuleVersion(
                id=m.new_id(),
                version_num=parsed.version or 1,
                effective_date=effective,
                content=text,
                content_json=parsed_to_json(parsed),
                parser_version=m.PARSER_VERSION,
                created_by="seed",
                approval_id=None,
                reason="Sample data",
            )
        )
        session.add(rule)
        session.add(
            m.RuleAuditLog(
                rule_id=rule.id,
                action="seeded",
                actor="seed",
                details={"file": f.name},
            )
        )
        n += 1
    session.commit()
    return n
