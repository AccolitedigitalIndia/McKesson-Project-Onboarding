"""Import people for the dev/QA password sign-in from a CSV file (ADR-0009).

An administrator uploads a CSV; each row becomes a user (staff or customer contact) with a tenant
membership, a role and a ``user_credential`` row **without a password**, so the person can choose
one the first time they open ``/login/ba``. This is the runtime twin of the ``PWLOGIN_0002``
migration: the same rows are written, with the same rules.

* **All or nothing.** The whole file is checked first, rows and database together (roles, tenants,
  duplicates). If anything is wrong nothing is written and every problem is listed with its line
  number, so the file can be fixed and uploaded again.
* **Nothing is overwritten.** A person who already exists (same email and user type) is reported as
  ``exists`` and left exactly as they are, password and roles included.
* **Secrets.** The date of birth and the answers are hashed (argon2id) before they are stored; the
  file's values are never stored or logged, and error messages name a line and a column, never a
  value.
* The caller (the staff BFF) checks that the sign-in is enabled for dev/QA and that the caller holds
  ``roles.manage``; this module only does the work.
"""

from __future__ import annotations

import asyncio
import csv
import io
import re
import uuid
from dataclasses import dataclass, field
from datetime import date

from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from session_login.password_login import check_slot
from session_login.passwords import hash_secret, normalise_answer, normalise_dob

log = get_logger(__name__)

# The columns of the file, in the order of the template. Matching ignores case and spaces.
COLUMNS = (
    "email",
    "display_name",
    "user_type",
    "tenant_code",
    "tenant_name",
    "role",
    "is_primary",
    "date_of_birth",
    "question_1",
    "answer_1",
    "question_2",
    "answer_2",
)
REQUIRED = (
    "email",
    "display_name",
    "user_type",
    "tenant_code",
    "date_of_birth",
    "question_1",
    "answer_1",
    "question_2",
    "answer_2",
)
MAX_ROWS = 100
MAX_BYTES = 256 * 1024
MAX_TENANT_NAME = 200

REQUIRED_MSG = "Required."
_EMAIL = re.compile(r"^[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+$")
_TENANT_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,24}$")
_TRUE = ("true", "yes", "y", "1")
_FALSE = ("false", "no", "n", "0", "")


@dataclass(frozen=True)
class Problem:
    """One thing wrong in the file. `line` is the line number in the file (the header is line 1);
    0 means the file as a whole. `column` is a column name or ``""``. No value is ever quoted."""

    line: int
    column: str
    message: str


class ImportRejected(ValueError):
    """The file cannot be imported; nothing was written. `problems` lists why."""

    def __init__(self, problems: list[Problem]) -> None:
        super().__init__(f"{len(problems)} problem(s) in the file")
        self.problems = problems


@dataclass(frozen=True)
class Row:
    line: int
    email: str
    display_name: str
    user_type: str
    tenant_code: str
    tenant_name: str
    role: str
    is_primary: bool
    dob_iso: str
    question_1: str
    answer_1: str
    question_2: str
    answer_2: str


@dataclass(frozen=True)
class RowResult:
    line: int
    status: str  # "created" | "exists"


@dataclass
class ImportResult:
    created: int = 0
    exists: int = 0
    rows: list[RowResult] = field(default_factory=list)


def _date_of_birth(value: str) -> str:
    """ISO ``YYYY-MM-DD``, or day first: ``DD/MM/YYYY``, ``DD-MM-YYYY``, ``DDMMYYYY``. Raises
    ValueError. A day-first reading is assumed for the other forms (``03/04/1990`` is 3 April)."""
    v = value.strip()
    m = re.fullmatch(r"(\d{2})[/-](\d{2})[/-](\d{4})", v) or re.fullmatch(
        r"(\d{2})(\d{2})(\d{4})", v
    )
    if m:
        day, month, year = (int(x) for x in m.groups())
        v = date(year, month, day).isoformat()  # ValueError for 31/02/1990
    return normalise_dob(v)


def parse(content: bytes) -> list[Row]:
    """The rows of the file, or `ImportRejected` listing everything wrong with its text. Does no
    database work (see `import_users` for the checks that need it)."""
    if len(content) > MAX_BYTES:
        raise ImportRejected([Problem(0, "", f"The file is larger than {MAX_BYTES // 1024} KB.")])
    try:
        raw = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportRejected([Problem(0, "", "The file must be UTF-8 text (a CSV).")]) from None
    reader = csv.reader(io.StringIO(raw))
    try:
        header = next(reader)
    except StopIteration:
        raise ImportRejected([Problem(0, "", "The file is empty.")]) from None
    except csv.Error:
        raise ImportRejected([Problem(1, "", "The file is not a readable CSV.")]) from None

    names = [h.strip().lower() for h in header]
    problems: list[Problem] = []
    for unknown in sorted(set(names) - set(COLUMNS)):
        problems.append(Problem(1, unknown[:40], "Unknown column."))
    for missing in (c for c in REQUIRED if c not in names):
        problems.append(Problem(1, missing, "Required column is missing."))
    if len(names) != len(set(names)):
        problems.append(Problem(1, "", "A column appears more than once."))
    if problems:
        raise ImportRejected(problems)

    rows: list[Row] = []
    seen: dict[tuple[str, str], int] = {}
    data: list[tuple[int, list[str]]] = []
    try:
        for record in reader:
            # `line_num` is the last line of the record; a quoted cell can span several lines.
            start = reader.line_num - sum(cell.count("\n") for cell in record)
            if any(cell.strip() for cell in record):  # blank lines are skipped
                data.append((start, record))
    except csv.Error:
        raise ImportRejected([Problem(0, "", "The file is not a readable CSV.")]) from None
    if not data:
        raise ImportRejected([Problem(0, "", "The file has no rows below the header.")])
    if len(data) > MAX_ROWS:
        raise ImportRejected([Problem(0, "", f"At most {MAX_ROWS} people per file.")])

    for line, cells in data:
        if len(cells) != len(names):
            problems.append(Problem(line, "", "The row has the wrong number of columns."))
            continue
        fields = {name: cell.strip() for name, cell in zip(names, cells, strict=True)}
        row = _row(line, fields, problems)
        if row is None:
            continue
        key = (row.email.lower(), row.user_type)
        if key in seen:
            problems.append(Problem(line, "email", f"Same person as line {seen[key]}."))
            continue
        seen[key] = line
        rows.append(row)
    if problems:
        raise ImportRejected(problems)
    return rows


def _row(line: int, rec: dict[str, str], problems: list[Problem]) -> Row | None:
    before = len(problems)

    def bad(column: str, message: str) -> None:
        problems.append(Problem(line, column, message))

    def get(name: str) -> str:
        return rec.get(name, "")

    email = get("email")
    if not email:
        bad("email", REQUIRED_MSG)
    elif not _EMAIL.match(email) or len(email) > 254:
        bad("email", "Not a valid email address.")
    name = get("display_name")
    if not name:
        bad("display_name", REQUIRED_MSG)
    elif len(name) > 200:
        bad("display_name", "At most 200 characters.")
    user_type = get("user_type").lower()
    if not user_type:
        bad("user_type", REQUIRED_MSG)
    elif user_type not in ("internal", "external"):
        bad("user_type", "Must be internal (staff) or external (customer contact).")
    tenant_name = get("tenant_name")
    if len(tenant_name) > MAX_TENANT_NAME:
        bad("tenant_name", f"At most {MAX_TENANT_NAME} characters.")
    tenant = get("tenant_code").upper()
    if not tenant:
        bad("tenant_code", REQUIRED_MSG)
    elif not _TENANT_CODE.match(tenant):
        bad("tenant_code", "Capital letters, digits and _, starting with a letter (2-25).")
    role = get("role")
    if user_type == "internal" and not role:
        bad("role", REQUIRED_MSG[:-1] + " for staff (internal).")
    if user_type == "external" and role:
        bad("role", "Leave empty for a customer contact (external).")
    flag = get("is_primary").lower()
    if flag not in _TRUE + _FALSE:
        bad("is_primary", "Use true or false.")
    if user_type == "internal" and flag in _TRUE:
        bad("is_primary", "Only a customer contact (external) can be primary.")
    dob = ""
    if not get("date_of_birth"):
        bad("date_of_birth", REQUIRED_MSG)
    else:
        try:
            dob = _date_of_birth(get("date_of_birth"))
        except ValueError:
            bad("date_of_birth", "Use YYYY-MM-DD (or DD/MM/YYYY, DD-MM-YYYY, DDMMYYYY).")
    for q in ("question_1", "question_2"):
        if not get(q):
            bad(q, REQUIRED_MSG)
        elif len(get(q)) > 200:
            bad(q, "At most 200 characters.")
    answers: dict[str, str] = {}
    for a in ("answer_1", "answer_2"):
        answers[a] = ""
        if not get(a):
            bad(a, REQUIRED_MSG)
            continue
        try:
            answers[a] = normalise_answer(get(a))
        except ValueError:
            bad(a, "At most 200 characters.")
    if len(problems) > before:
        return None
    return Row(
        line=line,
        email=email,
        display_name=name,
        user_type=user_type,
        tenant_code=tenant,
        tenant_name=tenant_name or tenant,
        role=role,
        is_primary=flag in _TRUE,
        dob_iso=dob,
        question_1=get("question_1"),
        answer_1=answers["answer_1"],
        question_2=get("question_2"),
        answer_2=answers["answer_2"],
    )


_ROLES = text(
    "SELECT group_name, uid FROM onboard.auth_group "
    "WHERE group_name = ANY(:names) AND is_active AND role_type = 'internal'"
)
_TENANTS = text(
    "SELECT upper(tenant_code) AS tenant_code, uid, tenant_type FROM onboard.tenant "
    "WHERE upper(tenant_code) = ANY(:c)"
)
_EXISTING = text(
    'SELECT lower(email) AS email, user_type FROM onboard."user" WHERE lower(email) = ANY(:emails)'
)


async def check_against_database(db: AsyncSession, rows: list[Row]) -> list[Problem]:
    """Problems that need the database: unknown roles, a tenant of the wrong kind."""
    problems: list[Problem] = []
    names = sorted({r.role for r in rows if r.user_type == "internal"})
    roles = {r.group_name for r in (await db.execute(_ROLES, {"names": names})).all()}
    tenants = {
        r.tenant_code: r.tenant_type
        for r in (await db.execute(_TENANTS, {"c": sorted({r.tenant_code for r in rows})})).all()
    }
    for row in rows:
        if row.user_type == "internal":
            if row.role not in roles:
                problems.append(Problem(row.line, "role", "No such staff role."))
            kind = tenants.get(row.tenant_code)
            if kind is None:
                problems.append(Problem(row.line, "tenant_code", "No such internal tenant."))
            elif kind != "internal":
                problems.append(Problem(row.line, "tenant_code", "Not an internal tenant."))
        else:
            kind = tenants.get(row.tenant_code)
            if kind == "internal":
                problems.append(
                    Problem(row.line, "tenant_code", "An internal tenant: use a customer code.")
                )
    return problems


@dataclass(frozen=True)
class PreparedImport:
    """A parsed file with the argon2 hashes of every row already made (no database involved)."""

    rows: list[Row]
    hashes: dict[int, tuple[str, str, str]]  # line -> (date of birth, answer 1, answer 2)


async def prepare_import(content: bytes) -> PreparedImport:
    """Parse the file and hash the secrets of every row, one hash at a time under a credential-check
    slot (three 64 MiB hashes per row are too heavy to run unbounded, and the hashing must not hold
    a database transaction open). Raises `ImportRejected` for a bad file and `CheckBusy` when no
    slot frees up in time. Call it BEFORE opening the transaction."""
    rows = parse(content)
    hashes: dict[int, tuple[str, str, str]] = {}
    async with check_slot():
        for row in rows:
            hashes[row.line] = (
                await asyncio.to_thread(hash_secret, row.dob_iso),
                await asyncio.to_thread(hash_secret, row.answer_1),
                await asyncio.to_thread(hash_secret, row.answer_2),
            )
    return PreparedImport(rows, hashes)


async def import_users(db: AsyncSession, prepared: PreparedImport) -> ImportResult:
    """Check against the database and create. Raises `ImportRejected` with nothing written. The
    caller owns the transaction: it must commit on return and roll back on any exception, so the
    whole file is created or none of it."""
    rows = prepared.rows
    problems = await check_against_database(db, rows)
    if problems:
        raise ImportRejected(sorted(problems, key=lambda p: (p.line, p.column)))

    emails = sorted({r.email.lower() for r in rows})
    existing = {
        (r.email, r.user_type) for r in (await db.execute(_EXISTING, {"emails": emails})).all()
    }
    result = ImportResult()
    for row in rows:
        if (row.email.lower(), row.user_type) in existing:
            result.exists += 1
            result.rows.append(RowResult(row.line, "exists"))
            continue
        await _create(db, row, prepared.hashes[row.line])
        result.created += 1
        result.rows.append(RowResult(row.line, "created"))
    return result


async def _create(db: AsyncSession, row: Row, hashes: tuple[str, str, str]) -> uuid.UUID:
    uid = (
        await db.execute(
            text(
                'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                "VALUES (:k, :e, :n, 'active') RETURNING uid"
            ),
            {"k": row.user_type, "e": row.email, "n": row.display_name},
        )
    ).scalar_one()

    tenant = (
        await db.execute(
            text("SELECT uid FROM onboard.tenant WHERE upper(tenant_code) = :c"),
            {"c": row.tenant_code},
        )
    ).scalar()
    if tenant is None:  # a customer tenant that does not exist yet (internal ones were checked)
        tenant = (
            await db.execute(
                text(
                    "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                    "VALUES (:c, 'external', :n) RETURNING uid"
                ),
                {"c": row.tenant_code, "n": row.tenant_name},
            )
        ).scalar_one()
    await db.execute(
        text(
            "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t) "
            "ON CONFLICT (user_uid, tenant_uid) DO NOTHING"
        ),
        {"u": uid, "t": tenant},
    )

    if row.user_type == "internal":
        await db.execute(
            text(
                "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                "SELECT :u, g.uid, :t FROM onboard.auth_group g WHERE g.group_name = :r "
                "ON CONFLICT (user_uid, group_uid, tenant_uid) DO NOTHING"
            ),
            {"u": uid, "t": tenant, "r": row.role},
        )
    else:
        await db.execute(
            text(
                "INSERT INTO onboard.user_addon_info (user_uid, user_type, okta_login, is_primary) "
                "VALUES (:u, 'external', :e, :p) ON CONFLICT (user_uid) DO NOTHING"
            ),
            {"u": uid, "e": row.email, "p": row.is_primary},
        )

    dob_hash, a1_hash, a2_hash = hashes
    await db.execute(
        text(
            "INSERT INTO onboard.user_credential "
            "(user_uid, dob_hash, question_1, answer_1_hash, question_2, answer_2_hash) "
            "VALUES (:u, :d, :q1, :a1, :q2, :a2) ON CONFLICT (user_uid) DO NOTHING"
        ),
        {
            "u": uid,
            "d": dob_hash,
            "q1": row.question_1,
            "a1": a1_hash,
            "q2": row.question_2,
            "a2": a2_hash,
        },
    )
    return uuid.UUID(str(uid))
