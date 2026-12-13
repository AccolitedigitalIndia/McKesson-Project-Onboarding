"""POST /api/admin/password-users/import: create people for the dev/QA password sign-in from a CSV.

Dev and QA only (ADR-0009): the route is mounted only where `PASSWORD_LOGIN` is on, which the
app allows only with ``ENVIRONMENT`` dev or qa, and the handler checks the environment again. Only
staff holding ``roles.manage`` (an administrator) may call it; the interceptor reads that from the
database on every call, and CSRF (Origin on unsafe methods) is checked like for every other route.

The body is the CSV itself (``Content-Type: text/csv``), so the staff app needs no multipart
upload. The people are created with no password: each chooses one on ``/login/ba``. See
``session_login.user_import`` for the file format and the rules; the file is checked as a whole
and nothing is written if any row is wrong.
"""

from __future__ import annotations

import time

from app.db.engine import get_sessionmaker, is_db_enabled
from app.routes.admin import ADMIN_PERMISSION, Admin
from authz_core import requires
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from mckesson_logging import get_logger
from session_login.password_login import CheckBusy, environment_allowed
from session_login.user_import import MAX_BYTES, ImportRejected, import_users, prepare_import
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

log = get_logger(__name__)

router = APIRouter(prefix="/api/admin/password-users", tags=["admin"])


@router.post("/import")
@requires(ADMIN_PERMISSION)
async def import_password_users(request: Request, admin: Admin) -> JSONResponse:
    if not environment_allowed():  # the route is only mounted in dev and qa; belt and braces
        raise HTTPException(status_code=404, detail="Not found")
    if not is_db_enabled():
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")
    if (request.headers.get("content-type") or "").split(";")[0].strip().lower() != "text/csv":
        raise HTTPException(status_code=415, detail="Send the file as text/csv")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="The file is too large")
    content = bytearray()
    async for chunk in request.stream():  # a chunked body has no Content-Length: cap it as it comes
        content += chunk
        if len(content) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="The file is too large")

    started = time.monotonic()
    try:
        # The heavy hashing (bounded by a credential-check slot) runs before a transaction opens.
        prepared = await prepare_import(bytes(content))
        async with get_sessionmaker()() as db, db.begin():
            result = await import_users(db, prepared)
    except CheckBusy as e:
        log.warning("password_users_import_busy", actor_user_id=str(admin.user_uid))
        raise HTTPException(status_code=503, detail="Busy. Try again in a moment.") from e
    except ImportRejected as e:
        log.warning(
            "password_users_import_refused",
            actor_user_id=str(admin.user_uid),
            problems=len(e.problems),
            duration_ms=round((time.monotonic() - started) * 1000, 2),
        )
        return JSONResponse(
            status_code=422,
            content={
                "errors": [
                    {"line": p.line, "column": p.column, "message": p.message}
                    for p in e.problems[:200]
                ]
            },
        )
    except IntegrityError as e:
        # Two imports of the same new person or tenant at once: the second one loses the race.
        log.warning("password_users_import_conflict", error=type(e).__name__)
        raise HTTPException(
            status_code=409, detail="Someone else is adding the same people. Try again."
        ) from e
    except SQLAlchemyError as e:
        log.error("password_users_import_failed", error=type(e).__name__)
        raise HTTPException(status_code=503, detail="The database could not be reached") from e

    log.info(
        "password_users_imported",
        actor_user_id=str(admin.user_uid),
        created=result.created,
        exists=result.exists,
        duration_ms=round((time.monotonic() - started) * 1000, 2),
    )
    return JSONResponse(
        {
            "created": result.created,
            "exists": result.exists,
            "rows": [{"line": r.line, "status": r.status} for r in result.rows],
        }
    )
