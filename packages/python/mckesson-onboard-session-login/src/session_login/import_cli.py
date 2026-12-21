"""Create people from a CSV file straight in the database (local, dev and QA only): the way to make
the first administrator, since the admin page needs one already.

    cd packages/python/mckesson-onboard-session-login
    ENVIRONMENT=dev DATABASE_URL=postgresql://... \
        poetry run python -m session_login.import_cli users.csv

The file has the columns of the admin page's template
(`apps/web-internal/public/templates/user-import-template.csv`) and the same rules: it is
checked as a whole and nothing is written if a row is wrong. Each person is created without a
password and chooses one on `/login/ba` with the date of birth and answers in the file. Keep the
file off the repository and delete it afterwards: it holds those answers in clear text. Only
counts and problems (line and column, never a value) are printed.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from session_login.password_login import CheckBusy, environment_allowed
from session_login.user_import import MAX_BYTES, ImportRejected, import_users, prepare_import


def _async_url(url: str) -> str:
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+asyncpg://" + url[len(prefix) :]
    return url


async def _run(path: Path, url: str) -> int:
    content = path.read_bytes()
    if len(content) > MAX_BYTES:
        sys.stderr.write("The file is larger than 256 KB.\n")
        return 2
    engine = create_async_engine(_async_url(url))
    try:
        prepared = await prepare_import(content)
        async with async_sessionmaker(engine)() as db, db.begin():
            result = await import_users(db, prepared)
    except ImportRejected as e:
        sys.stderr.write("Nothing was imported. Fix these and run it again:\n")
        for p in e.problems:
            where = f"line {p.line}" if p.line > 0 else "file"
            sys.stderr.write(f"  {where}, {p.column}: {p.message}\n")
        return 1
    except CheckBusy:
        sys.stderr.write("Too busy. Try again.\n")
        return 1
    finally:
        await engine.dispose()
    sys.stdout.write(f"{result.created} created, {result.exists} already existed.\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        sys.stderr.write("Usage: python -m session_login.import_cli <users.csv>\n")
        return 2
    if not environment_allowed():
        sys.stderr.write("ENVIRONMENT must be local, dev or qa. Nothing was done.\n")
        return 2
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        sys.stderr.write("DATABASE_URL is not set. Nothing was done.\n")
        return 2
    path = Path(args[0])
    if not path.is_file():
        sys.stderr.write("The file was not found.\n")
        return 2
    return asyncio.run(_run(path, url))


if __name__ == "__main__":
    raise SystemExit(main())
