"""Customer repository — Postgres when `DATABASE_URL` is set, else in-memory.

Routes call this module (async) instead of `customers_store` directly.

- `DATABASE_URL` unset: every call delegates to `customers_store` (the
  fixture-backed in-memory store), so tests and no-DB local runs behave as
  before.
- `DATABASE_URL` set: reads/writes go to Postgres; the schema is created by
  Alembic and loaded from `customers.json` by `scripts/seed_customers.py`.

Identifiers: in the database every row has a UUID `id`. The readable
`customers.customer_code` (e.g. "cust-patel-ophthalmology") is what the API,
URLs and `CustomerProfile.id` use; the UUID never leaves this module. All
public functions here take and return customer *codes*.

Also owns the Okta-user → customer link (`customer_users`): identity is bound
to the immutable `sub`, and the invited email is only used once, at first
login, to claim a pre-registered invite.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.data import customers_store
from app.db import models as m
from app.db.engine import get_sessionmaker, is_db_enabled
from shared_api.schemas import AIInsightItem, CustomerProfile, RegulatoryVerificationRecord
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


class DatabaseNotConfigured(RuntimeError):
    """Raised by user-link operations when `DATABASE_URL` is not set."""


@dataclass(frozen=True)
class CustomerLink:
    customer_code: str
    customer_name: str
    role: str


# ── helpers ────────────────────────────────────────────────────────────────


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_ts(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _address_row(customer_uuid: UUID, kind: str, position: int, a: Any) -> dict[str, Any]:
    return {
        "customer_id": customer_uuid,
        "kind": kind,
        "position": position,
        "line_1": a.line_1,
        "line_2": a.line_2,
        "city": a.city,
        "state": a.state,
        "zip": a.zip,
    }


def _verification_row(
    customer_uuid: UUID, position: int, v: RegulatoryVerificationRecord
) -> dict[str, Any]:
    return {
        "verification_code": v.id,
        "customer_id": customer_uuid,
        "position": position,
        "type": v.type.value,
        "identifier": v.identifier,
        "status": v.status.value,
        "source": v.source,
        "issues": list(v.issues),
        "checked_at": _parse_ts(v.checked_at),
        "details": v.details,
    }


async def _uuid_for_code(session: AsyncSession, customer_code: str) -> UUID | None:
    return (
        await session.execute(
            select(m.customers.c.id).where(m.customers.c.customer_code == customer_code)
        )
    ).scalar_one_or_none()


async def _load(
    session: AsyncSession, customer_codes: Sequence[str] | None
) -> list[CustomerProfile]:
    """Assemble CustomerProfile models for the given customer codes (all when None)."""
    c = m.customers
    q = select(c).order_by(c.c.created_at, c.c.customer_code)
    if customer_codes is not None:
        q = q.where(c.c.customer_code.in_(customer_codes))
    customer_rows = (await session.execute(q)).mappings().all()
    ids = [r["id"] for r in customer_rows]
    if not ids:
        return []

    addrs = (
        (
            await session.execute(
                select(m.customer_addresses)
                .where(m.customer_addresses.c.customer_id.in_(ids))
                .order_by(m.customer_addresses.c.position)
            )
        )
        .mappings()
        .all()
    )
    contacts = (
        (
            await session.execute(
                select(m.customer_contacts)
                .where(m.customer_contacts.c.customer_id.in_(ids))
                .order_by(m.customer_contacts.c.position)
            )
        )
        .mappings()
        .all()
    )
    verifs = (
        (
            await session.execute(
                select(m.regulatory_verifications)
                .where(m.regulatory_verifications.c.customer_id.in_(ids))
                .order_by(m.regulatory_verifications.c.position)
            )
        )
        .mappings()
        .all()
    )

    profiles: list[CustomerProfile] = []
    for r in customer_rows:
        uid = r["id"]
        code = r["customer_code"]
        legal = next((a for a in addrs if a["customer_id"] == uid and a["kind"] == "legal"), None)
        if legal is None:
            raise ValueError(f"Customer '{code}' has no legal address row")
        spend = r["estimated_annual_purchase_usd"]
        profiles.append(
            CustomerProfile.model_validate(
                {
                    "id": code,
                    "archetype": r["archetype"],
                    "business_info": {
                        "legal_name": r["legal_name"],
                        "dba": r["dba"],
                        "specialty": r["specialty"],
                        "tax_id": r["tax_id"],
                        "npi": r["npi"],
                        "dea": r["dea"],
                        "gln": r["gln"],
                        "hin": r["hin"],
                        "state_license_number": r["state_license_number"],
                        "state_license_expiry": r["state_license_expiry"],
                        "website": r["website"],
                        "estimated_annual_purchase_usd": None if spend is None else float(spend),
                    },
                    "legal_address": dict(legal),
                    "ship_to_addresses": [
                        dict(a) for a in addrs if a["customer_id"] == uid and a["kind"] == "ship_to"
                    ],
                    "contacts": [dict(x) for x in contacts if x["customer_id"] == uid],
                    "verifications": [
                        {
                            **dict(v),
                            "id": v["verification_code"],
                            "checked_at": _iso(v["checked_at"]),
                        }
                        for v in verifs
                        if v["customer_id"] == uid
                    ],
                    "created_at": _iso(r["created_at"]),
                    "updated_at": _iso(r["updated_at"]),
                }
            )
        )
    return profiles


# ── seeding (used by scripts/seed_customers.py and debug reseed) ───────────


async def seed_customers(session: AsyncSession, customers: Iterable[CustomerProfile]) -> int:
    """Idempotently upsert customers and replace their child rows. Returns count.

    The caller owns the transaction (commit/rollback). The fixture's `id`
    ("cust-...") is stored as `customer_code`; Postgres generates the UUID.
    """
    count = 0
    for cust in customers:
        b = cust.business_info
        values = {
            "customer_code": cust.id,
            "archetype": cust.archetype.value,
            "legal_name": b.legal_name,
            "dba": b.dba,
            "specialty": b.specialty,
            "tax_id": b.tax_id,
            "npi": b.npi,
            "dea": b.dea,
            "gln": b.gln,
            "hin": b.hin,
            "state_license_number": b.state_license_number,
            "state_license_expiry": b.state_license_expiry,
            "website": b.website,
            "estimated_annual_purchase_usd": b.estimated_annual_purchase_usd,
            "created_at": _parse_ts(cust.created_at),
            "updated_at": _parse_ts(cust.updated_at),
        }
        stmt = pg_insert(m.customers).values(**values)
        customer_uuid: UUID = (
            await session.execute(
                stmt.on_conflict_do_update(
                    index_elements=[m.customers.c.customer_code],
                    set_={
                        k: v for k, v in values.items() if k not in ("customer_code", "created_at")
                    },
                ).returning(m.customers.c.id)
            )
        ).scalar_one()
        # Children are replaced wholesale: the fixture is the source of truth
        # for seeded customers, and this makes reseed/reset a re-run of seed.
        # customer_users is deliberately left alone.
        for table in (m.customer_addresses, m.customer_contacts, m.regulatory_verifications):
            await session.execute(delete(table).where(table.c.customer_id == customer_uuid))
        addr_rows = [_address_row(customer_uuid, "legal", 0, cust.legal_address)]
        addr_rows += [
            _address_row(customer_uuid, "ship_to", i, a)
            for i, a in enumerate(cust.ship_to_addresses)
        ]
        await session.execute(insert(m.customer_addresses), addr_rows)
        if cust.contacts:
            await session.execute(
                insert(m.customer_contacts),
                [
                    {
                        "customer_id": customer_uuid,
                        "position": i,
                        "role": c.role.value,
                        "first_name": c.first_name,
                        "last_name": c.last_name,
                        "title": c.title,
                        "phone": c.phone,
                        "email": c.email,
                    }
                    for i, c in enumerate(cust.contacts)
                ],
            )
        if cust.verifications:
            await session.execute(
                insert(m.regulatory_verifications),
                [_verification_row(customer_uuid, i, v) for i, v in enumerate(cust.verifications)],
            )
        count += 1
    return count


# ── customer reads / writes ────────────────────────────────────────────────


async def get(customer_code: str) -> CustomerProfile | None:
    if not is_db_enabled():
        return customers_store.get(customer_code)
    async with get_sessionmaker()() as session:
        found = await _load(session, [customer_code])
        return found[0] if found else None


async def list_all() -> list[CustomerProfile]:
    if not is_db_enabled():
        return customers_store.list_all()
    async with get_sessionmaker()() as session:
        return await _load(session, None)


async def upsert_verifications(
    customer_code: str, records: Iterable[RegulatoryVerificationRecord]
) -> list[RegulatoryVerificationRecord]:
    """Same contract as `customers_store.upsert_verifications` (one per type,
    overwrite in place, append new types). Raises KeyError for unknown customers."""
    if not is_db_enabled():
        return customers_store.upsert_verifications(customer_code, records)
    v = m.regulatory_verifications
    async with get_sessionmaker()() as session, session.begin():
        customer_uuid = await _uuid_for_code(session, customer_code)
        if customer_uuid is None:
            raise KeyError(f"No customer '{customer_code}'")
        next_pos = (
            await session.execute(
                select(func.coalesce(func.max(v.c.position), -1)).where(
                    v.c.customer_id == customer_uuid
                )
            )
        ).scalar_one() + 1
        for rec in records:
            row = _verification_row(customer_uuid, next_pos, rec)
            res = await session.execute(
                update(v)
                .where(v.c.customer_id == customer_uuid, v.c.type == rec.type.value)
                .values({k: val for k, val in row.items() if k not in ("customer_id", "position")})
                .returning(v.c.id)
            )
            if res.first() is None:
                await session.execute(insert(v).values(**row))
                next_pos += 1
        found = await _load(session, [customer_code])
        return found[0].verifications


async def exists(customer_code: str) -> bool:
    if not is_db_enabled():
        return customers_store.get(customer_code) is not None
    async with get_sessionmaker()() as session:
        return await _uuid_for_code(session, customer_code) is not None


# ── insights ───────────────────────────────────────────────────────────────


async def get_insights(customer_code: str) -> list[AIInsightItem]:
    """AI insight cards for a customer (empty list when it has none)."""
    if not is_db_enabled():
        from app.data.fixtures import load_insights

        return [i.model_copy(deep=True) for i in load_insights() if i.customer_id == customer_code]
    ins = m.customer_insights
    async with get_sessionmaker()() as session:
        rows = (
            (
                await session.execute(
                    select(ins)
                    .join(m.customers, m.customers.c.id == ins.c.customer_id)
                    .where(m.customers.c.customer_code == customer_code)
                    .order_by(ins.c.position)
                )
            )
            .mappings()
            .all()
        )
    return [
        AIInsightItem.model_validate(
            {
                "id": r["insight_code"],
                "customer_id": customer_code,
                "type": r["type"],
                "summary_bullets": r["summary_bullets"],
                "field": r["field"],
                "confidence": float(r["confidence"]),
                "source": r["source"],
            }
        )
        for r in rows
    ]


async def seed_insights(
    session: AsyncSession, customers: Iterable[CustomerProfile], insights: Iterable[AIInsightItem]
) -> int:
    """Replace the insights of every seeded customer from the fixture. Returns count.

    Must run after `seed_customers` (needs the customer rows). The caller owns
    the transaction. Insights for customers outside `customers` are untouched.
    """
    codes = [c.id for c in customers]
    uuids = {
        code: uid
        for code, uid in (
            await session.execute(
                select(m.customers.c.customer_code, m.customers.c.id).where(
                    m.customers.c.customer_code.in_(codes)
                )
            )
        ).tuples()
    }
    await session.execute(
        delete(m.customer_insights).where(m.customer_insights.c.customer_id.in_(uuids.values()))
    )
    rows: list[dict[str, Any]] = []
    positions: dict[str, int] = {}
    for item in insights:
        uid = uuids.get(item.customer_id)
        if uid is None:
            raise ValueError(
                f"Insight '{item.id}' references unknown customer '{item.customer_id}'"
            )
        pos = positions.get(item.customer_id, 0)
        positions[item.customer_id] = pos + 1
        rows.append(
            {
                "insight_code": item.id,
                "customer_id": uid,
                "position": pos,
                "type": item.type.value,
                "summary_bullets": list(item.summary_bullets),
                "field": item.field,
                "confidence": item.confidence,
                "source": item.source,
            }
        )
    if rows:
        await session.execute(insert(m.customer_insights), rows)
    return len(rows)


async def reset() -> None:
    """Return customer data to the fixture state (debug reseed)."""
    if not is_db_enabled():
        customers_store.reset()
        return
    from app.data.fixtures import load_customers, load_insights

    customers = load_customers()
    async with get_sessionmaker()() as session, session.begin():
        await seed_customers(session, customers)
        await seed_insights(session, customers, load_insights())


# ── Okta user → customer link ──────────────────────────────────────────────


def _require_db() -> None:
    if not is_db_enabled():
        raise DatabaseNotConfigured("DATABASE_URL is not set")


async def _link_for_sub(session: AsyncSession, sub: str) -> CustomerLink | None:
    u = m.customer_users
    row = (
        (
            await session.execute(
                select(m.customers.c.customer_code, u.c.role, m.customers.c.legal_name)
                .join(m.customers, m.customers.c.id == u.c.customer_id)
                .where(u.c.okta_sub == sub, u.c.status == "active")
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return CustomerLink(row["customer_code"], row["legal_name"], row["role"])


async def get_link_for_sub(sub: str) -> CustomerLink | None:
    _require_db()
    async with get_sessionmaker()() as session:
        return await _link_for_sub(session, sub)


async def claim_invite(sub: str, email: str) -> CustomerLink | None:
    """Bind `sub` to the pending invite for `email`, once. Returns the link.

    This is the automatic "binding" step: it runs on the user's first login
    (via GET /me), fills `okta_sub`, and flips the row to `active`. Row-locks
    the invite so two simultaneous first logins can't both claim it; the UNIQUE
    constraint on okta_sub stops one identity claiming two invites.
    """
    _require_db()
    u = m.customer_users
    try:
        async with get_sessionmaker()() as session, session.begin():
            invite_id = (
                await session.execute(
                    select(u.c.id)
                    .where(
                        func.lower(u.c.invited_email) == email.lower(),
                        u.c.okta_sub.is_(None),
                        u.c.status == "invited",
                    )
                    .order_by(u.c.created_at, u.c.id)
                    .limit(1)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if invite_id is None:
                return None
            await session.execute(
                update(u)
                .where(u.c.id == invite_id)
                .values(okta_sub=sub, status="active", bound_at=func.now())
            )
    except IntegrityError:
        # Lost a race: this sub got bound by a concurrent request. Fall through
        # to the plain lookup.
        pass
    return await get_link_for_sub(sub)


async def add_invite(email: str, customer_code: str, role: str = "member") -> None:
    """Pre-register `email` for the customer with `customer_code` (admin CLI). Idempotent.

    Raises KeyError for an unknown customer code.
    """
    _require_db()
    u = m.customer_users
    async with get_sessionmaker()() as session, session.begin():
        customer_uuid = await _uuid_for_code(session, customer_code)
        if customer_uuid is None:
            raise KeyError(f"No customer '{customer_code}'")
        await session.execute(
            pg_insert(u)
            .values(customer_id=customer_uuid, invited_email=email.strip(), role=role)
            .on_conflict_do_nothing()
        )
