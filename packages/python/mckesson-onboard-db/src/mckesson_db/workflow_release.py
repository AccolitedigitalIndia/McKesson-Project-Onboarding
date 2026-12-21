# ruff: noqa: E501
"""Make a release of a workflow version: a frozen folder of scripts and the Alembic revision that loads it.

A version of the workflow reaches QA and production as a migration. Developers build and test the
draft locally (the scripts in ``services/mckesson-onboard-workflow-runner/itests/db``, the runner UI,
Claude). When it is ready, this module freezes it::

    python -m mckesson_db.workflow_release --workflow onboarding_v2 --version 2 --name onboarding_v2_2 \\
        --replaces 1 --note "Sprint 14: QA fixes"

* ``--replaces K`` (same sprint, the version was only in QA): the new version becomes current and
  version K is retired. A published version cannot be edited (the database refuses it), so a fix is a
  new version and the old snapshot stays in the table as a retired row.
* no ``--replaces`` (a new sprint): the new version becomes current and every older one stays
  published. Cases keep the version they started on in both cases.

What it writes (it never overwrites an existing folder or revision):

* ``migrations/releases/<name>/``: the reference scripts (``005`` and ``006``, the dev and test users,
  are left out), the workflow script and ``190_publish.sql`` (approve, build the snapshot, publish, make
  current), all as FINAL text: every ``ON CONFLICT ... DO UPDATE`` of the reference scripts becomes
  ``DO NOTHING``, so a release adds what is missing and never overwrites a row someone changed in QA
  or production. A row that has to change is an explicit statement in a revision of its own.
* ``migrations/versions/WFR_<n>_release_<name>.py``: self-contained (a migration is a frozen
  snapshot of one change), applied only when ``APPLY_WORKFLOW_RELEASES`` is true (the migrate Job
  sets it; local runs, tests and CI do not).

The workflow script must already name the version it builds (``version_no = N``): it is the
developers' text and is not rewritten.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterator
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = PACKAGE_ROOT.parents[2]
DEFAULT_SOURCE = REPO_ROOT / "services" / "mckesson-onboard-workflow-runner" / "itests" / "db"

# The users of the local scripts: not part of a release (a release creates no user: an existing admin approves it).
SKIPPED_SCRIPTS = {"005_dev_users.sql", "006_staff_users.sql"}
DEV_APPROVER = "00000000-0000-0000-0002-000000000001"
APPROVER_TOKEN = "__RELEASE_APPROVER__"  # the revision puts an existing admin's uid here
SYSTEM_USER = "ffffffff-ffff-ffff-ffff-ffffffffffff"

_DO_UPDATE = re.compile(r"DO\s+UPDATE\s+SET\b", re.IGNORECASE)
_RETURNING = re.compile(r"\bRETURNING\b", re.IGNORECASE)
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


def insert_only(sql: str) -> str:
    """Turn every ``ON CONFLICT ... DO UPDATE SET ...`` into ``ON CONFLICT ... DO NOTHING``.

    Quote-aware (a string may hold ``DO UPDATE SET`` or a semicolon) and comment-preserving. The SET
    list is dropped up to the end of its statement; a ``RETURNING`` after it is refused, because
    dropping it would change what the statement gives back.
    """
    out: list[str] = []
    skipped: list[str] = []
    skipping = False
    quoted = False
    i, n = 0, len(sql)
    while i < n:
        char = sql[i]
        if quoted:
            (skipped if skipping else out).append(char)
            quoted = char != "'"
            i += 1
            continue
        if char == "'":
            quoted = True
            (skipped if skipping else out).append(char)
            i += 1
            continue
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end < 0 else end
            if not skipping:
                out.append(sql[i:end])
            i = end
            continue
        if char == ";":
            if skipping and _RETURNING.search("".join(skipped)):
                raise ValueError("a DO UPDATE with RETURNING cannot be turned into DO NOTHING")
            skipping = False
            skipped = []
            out.append(char)
            i += 1
            continue
        if skipping:
            skipped.append(char)
        else:
            match = _DO_UPDATE.match(sql, i)
            if match and (i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_")):
                out.append("DO NOTHING")
                skipping = True
                i = match.end()
                continue
            out.append(char)
        i += 1
    if skipping and _RETURNING.search("".join(skipped)):
        raise ValueError("a DO UPDATE with RETURNING cannot be turned into DO NOTHING")
    return "".join(out)


_UNSUPPORTED = re.compile(r"\$[A-Za-z_]*\$|/\*")
_REWRITE = re.compile(r"^\s*(UPDATE|DELETE|TRUNCATE)\b", re.IGNORECASE)


def split_statements(sql: str) -> list[str]:
    """The statements of a script, split the way the release revision splits them (a semicolon outside
    a quoted string ends one; a ``--`` comment is dropped)."""
    out: list[str] = []
    current: list[str] = []
    quoted = False
    i = 0
    while i < len(sql):
        char = sql[i]
        if quoted:
            current.append(char)
            quoted = char != "'"
        elif char == "'":
            quoted = True
            current.append(char)
        elif sql.startswith("--", i):
            while i < len(sql) and sql[i] != "\n":
                i += 1
            continue
        elif char == ";":
            statement = "".join(current).strip()
            if statement:
                out.append(statement)
            current = []
        else:
            current.append(char)
        i += 1
    tail = "".join(current).strip()
    if tail:
        out.append(tail)
    return out


def unsupported_syntax(sql: str) -> str | None:
    """``$$`` / ``$tag$`` quoting or a ``/* */`` comment outside a string, which the splitter of the
    release revision does not understand (it would cut a function body at its first semicolon)."""
    code: list[str] = []
    quoted = False
    i = 0
    while i < len(sql):
        char = sql[i]
        if quoted:
            quoted = char != "'"
        elif char == "'":
            quoted = True
        elif sql.startswith("--", i):
            while i < len(sql) and sql[i] != "\n":
                i += 1
            continue
        else:
            code.append(char)
        i += 1
    match = _UNSUPPORTED.search("".join(code))
    return match.group(0) if match else None


def rewrites(sql: str) -> list[str]:
    """The UPDATE / DELETE / TRUNCATE statements of a script (whitespace collapsed): the ones that change
    rows that may already exist (a release otherwise only adds what is missing)."""
    return [" ".join(st.split()) for st in split_statements(sql) if _REWRITE.match(st)]


_TARGET = re.compile(r"^(UPDATE|DELETE\s+FROM|TRUNCATE(?:\s+TABLE)?)\s+([\w.]+)", re.IGNORECASE)


def rewrite_scope(statement: str) -> tuple[str, str | None]:
    """(what it does, its scope) for a rewriting statement. The scope is ``None`` when the statement is
    limited to nothing a release owns: it then needs ``--allow-updates``. A release owns the draft
    versions its scripts name (``version_no = N``: the database refuses any change to a published one) and rows still as seeded (``updated_by`` the system user)."""
    match = _TARGET.match(statement)
    what = (
        f"{' '.join(match.group(1).upper().split())} {match.group(2)}" if match else statement[:60]
    )
    if re.search(r"\bversion_no\s*=\s*\d+\b", statement):
        return (
            what,
            "only a draft workflow version (the database refuses changes to a published one)",
        )
    if re.search(rf"\bupdated_by\s*=\s*'{SYSTEM_USER}'", statement):
        return what, "only rows nobody edited since the seed, ie updated_by is the system user"
    return what, None


def freeze(sql: str) -> str:
    """A local script as it goes into a release: insert-only, and approved by the approver the revision names."""
    return insert_only(sql).replace(DEV_APPROVER, APPROVER_TOKEN)


def version_numbers(sql: str) -> set[int]:
    """The ``version_no = N`` literals of a script (what it says it builds)."""
    return {int(m.group(1)) for m in re.finditer(r"version_no\s*=\s*(\d+)", sql)}


def publish_script(template: str, *, workflow_key: str, version: int) -> str:
    """The publish script of a release, from the local ``190_publish_v2.sql``.

    Its version, workflow key and approver are replaced; the rest (the snapshot SQL) is kept as it is.
    """
    if DEV_APPROVER not in template:
        raise ValueError("the publish script does not name the dev approver: it changed shape")
    text = template.replace(DEV_APPROVER, APPROVER_TOKEN)
    text, count = re.subn(r"version_no\s*=\s*\d+", f"version_no = {version}", text)
    if not count:
        raise ValueError("the publish script has no version_no = N to set")
    text, count = re.subn(
        r"workflow_key\s+IN\s*\([^)]*\)", f"workflow_key IN ('{workflow_key}')", text
    )
    if not count:
        raise ValueError("the publish script has no workflow_key IN (...) to set")
    return text.replace("onboarding_v2", workflow_key)


def _next_revision(versions_dir: Path) -> str:
    numbers = [
        int(m.group(1))
        for p in versions_dir.glob("WFR_*.py")
        if (m := re.match(r"WFR_(\d+)_", p.name))
    ]
    return f"WFR_{(max(numbers) if numbers else 0) + 1:04d}"


def _head(migrations_dir: Path) -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(migrations_dir.parent / "alembic.ini"))
    config.set_main_option("script_location", str(migrations_dir))
    heads = ScriptDirectory.from_config(config).get_heads()
    if len(heads) != 1:
        raise ValueError(f"there must be exactly one head to base a release on, found {heads}")
    return heads[0]


def _scripts(source: Path) -> Iterator[Path]:
    for path in sorted(source.glob("*.sql")):
        if path.name not in SKIPPED_SCRIPTS:
            yield path


def generate(
    *,
    workflow_key: str,
    version: int,
    name: str,
    replaces: int | None = None,
    note: str = "",
    source: Path = DEFAULT_SOURCE,
    migrations_dir: Path = PACKAGE_ROOT / "migrations",
    down_revision: str | None = None,
    allow_updates: bool = False,
) -> tuple[Path, Path]:
    """Write the folder and the revision; return (folder, revision file)."""
    if not _NAME.match(name) or not _NAME.match(workflow_key):
        raise ValueError("--name and --workflow are lower-case words with underscores")
    if version < 1 or (replaces is not None and not 1 <= replaces < version):
        raise ValueError("--version is 1 or more, and --replaces is an older version")
    folder = migrations_dir / "releases" / name
    versions_dir = migrations_dir / "versions"
    if folder.exists():
        raise FileExistsError(f"{folder} exists: a release is frozen, never overwritten")
    workflow_script = next(iter(sorted((source / "v2").glob("100_*.sql"))), None)
    publish_template = next(iter(sorted((source / "v2").glob("190_*.sql"))), None)
    if workflow_script is None or publish_template is None:
        raise FileNotFoundError(f"{source}/v2 has no 100_*.sql and 190_*.sql")
    named = version_numbers(workflow_script.read_text(encoding="utf-8"))
    if named != {version}:
        raise ValueError(
            f"{workflow_script.name} builds version(s) {sorted(named)}, not {version}: edit the "
            "local script to build the version you are releasing, then run this again"
        )

    revision = _next_revision(versions_dir)
    base = down_revision or _head(migrations_dir)
    frozen: dict[str, str] = {}
    listed: list[str] = []
    unscoped: list[str] = []
    for path in [*_scripts(source), workflow_script]:
        original = path.read_text(encoding="utf-8")
        found = unsupported_syntax(original)
        if found:
            raise ValueError(
                f"{path.name} uses {found!r}: the release loader splits statements at semicolons "
                "and does not understand $-quoting or /* */ comments. Write it another way."
            )
        for statement in rewrites(original):
            what, scope = rewrite_scope(statement)
            listed.append(
                f"{path.name}: {what}: {scope or 'NOT limited to rows this release owns'}"
            )
            if scope is None:
                unscoped.append(f"{path.name}: {statement[:200]}")
        frozen[path.name] = freeze(original)
    if unscoped and not allow_updates:
        raise ValueError(
            "These statements rewrite rows that may already exist and are not limited to the version "
            "this release builds or to rows still as seeded (a release otherwise only adds what is "
            "missing). Limit them, or run again with --allow-updates if they are meant:\n  "
            + "\n  ".join(unscoped)
        )
    frozen["190_publish.sql"] = publish_script(
        publish_template.read_text(encoding="utf-8"), workflow_key=workflow_key, version=version
    )
    folder.mkdir(parents=True)
    for file_name, text in frozen.items():
        (folder / file_name).write_text(text, encoding="utf-8", newline="\n")
    revision_file = versions_dir / f"{revision}_release_{name}.py"
    revision_file.write_text(
        _REVISION.format(
            revision=revision,
            down_revision=base,
            name=name,
            workflow_key=workflow_key,
            version=version,
            replaces=repr(replaces),
            note=(note or f"Release of {workflow_key} version {version}.").replace('"""', "'''"),
            rewrites=(
                "\nStatements that change rows that may already exist (each is limited as shown):\n\n"
                + "\n".join(f"* {line.replace(chr(34) * 3, chr(39) * 3)}" for line in listed)
                + "\n"
                if listed
                else ""
            ),
            effect=(
                f"version {replaces} is retired (its snapshot stays as a retired row)"
                if replaces
                else "every older version stays published"
            ),
        ),
        encoding="utf-8",
        newline="\n",
    )
    return folder, revision_file


_REVISION = '''# ruff: noqa: E501
"""Database migration (Alembic), not a test: releases {workflow_key} version {version}.

{note}

Loads the frozen scripts of ``migrations/releases/{name}/`` (reference data that is missing, never
overwritten; the workflow) and publishes version {version}, which becomes the
current one; {effect}. Cases keep the version they started on.
{rewrites}
Applied only when ``APPLY_WORKFLOW_RELEASES`` is true (the migrate Job sets it); otherwise it logs
``workflow_release_skipped`` and records the revision without loading anything. To load it later:
``alembic downgrade <the revision before>`` (this does nothing to the data) and upgrade again with the
flag. Skipped when the version is already published or retired, and when no active internal user holds the
``portal.admin`` role (the approver): it then logs an error (``workflow_release_skipped ... reason=no_approver``)
and records itself, so create the first administrator and use the retry Job (``infra/devops/jobs/workflow-release-retry.yaml``)
to load it (a retry re-runs only this revision: an earlier release skipped for the same reason needs its own retry).
A draft with this version number made by a person is never loaded into: ``reason=draft_not_ours``. To go on,
delete that draft, or renumber it (the Configurator makes the next draft the next number), then run the retry Job. The
check runs under the workflow's row lock (``FOR UPDATE``, the lock the Configurator takes before it numbers a draft), so a
draft cannot appear between the check and the load.
The downgrade does nothing: a published version cannot be withdrawn.

Revision ID: {revision}
Revises: {down_revision}
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "{revision}"
down_revision = "{down_revision}"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

_RELEASE = "{name}"
_WORKFLOW_KEY = "{workflow_key}"
_VERSION_NO = {version}
_REPLACES = {replaces}  # the version retired by this release, or None
_SYSTEM_USER = "ffffffff-ffff-ffff-ffff-ffffffffffff"
_MCKESSON_TENANT = "00000000-0000-0000-0000-000000010000"
_PS_TENANT = "00000000-0000-0000-0000-000000020000"
_FOLDER = Path(__file__).resolve().parents[1] / "releases" / _RELEASE


def _statements(sql: str) -> list[str]:
    """Split a script into its statements: a semicolon outside a quoted string ends one; a ``--`` comment
    runs to the end of the line, outside a string. Each is run on its own (asyncpg takes one command per call)."""
    out: list[str] = []
    current: list[str] = []
    quoted = False
    i = 0
    while i < len(sql):
        char = sql[i]
        if quoted:
            current.append(char)
            quoted = char != "'"
        elif char == "'":
            quoted = True
            current.append(char)
        elif sql.startswith("--", i):
            while i < len(sql) and sql[i] != "\\n":
                i += 1
            continue
        elif char == ";":
            statement = "".join(current).strip()
            if statement:
                out.append(statement)
            current = []
        else:
            current.append(char)
        i += 1
    tail = "".join(current).strip()
    if tail:
        out.append(tail)
    return out


def _restore_system_user(bind: sa.engine.Connection) -> None:
    """The release names the system user ("Workflow engine", migration 0003) as the author of every row it
    writes, and the audit foreign keys need that user to exist. A database that lost it (dev did) would make the
    first insert fail and roll the whole upgrade back, so it is put back exactly as 0003 and MTIS_0001 made it:
    the disabled internal user and its memberships of the McKesson and Provider Solutions tenants."""
    exists = bind.execute(
        sa.text('SELECT 1 FROM onboard."user" WHERE uid = :u'), {{"u": _SYSTEM_USER}}
    ).scalar_one_or_none()
    if exists:
        return
    bind.execute(
        sa.text(
            'INSERT INTO onboard."user" (uid, user_type, email, display_name, status) '
            "VALUES (:u, 'internal', 'workflow-engine@system.invalid', 'Workflow engine', 'disabled') "
            "ON CONFLICT (uid) DO NOTHING"
        ),
        {{"u": _SYSTEM_USER}},
    )
    bind.execute(
        sa.text(
            "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) SELECT :u, t.uid FROM onboard.tenant t "
            "WHERE t.uid IN (:mck, :ps) ON CONFLICT (user_uid, tenant_uid) DO NOTHING"
        ),
        {{"u": _SYSTEM_USER, "mck": _MCKESSON_TENANT, "ps": _PS_TENANT}},
    )
    log.warning("system_user_restored release=%s user=%s", _RELEASE, _SYSTEM_USER)


def upgrade() -> None:
    if os.getenv("APPLY_WORKFLOW_RELEASES", "").strip().lower() not in ("1", "true", "yes"):
        log.warning("workflow_release_skipped release=%s reason=APPLY_WORKFLOW_RELEASES_not_true", _RELEASE)
        return
    bind = op.get_bind()
    # The workflow's row, the lock the Configurator takes before it numbers a new draft: nobody can add a version with this
    # number between the check below and the load. Held until the migration's transaction ends.
    # migrations/env.py sets lock_timeout for the whole run (MIGRATION_LOCK_TIMEOUT_SECONDS, default 120): a lock someone
    # else holds fails the deploy with an error and does not hang it. The load blocks drafting in the Configurator
    # (409 draft_busy) only for its own few seconds.
    bind.execute(sa.text("SELECT w.uid FROM config.workflow w WHERE w.workflow_key = :k FOR UPDATE"), {{"k": _WORKFLOW_KEY}})
    existing = bind.execute(
        sa.text(
            "SELECT v.status, v.created_by FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid "
            "WHERE w.workflow_key = :k AND v.version_no = :n"
        ),
        {{"k": _WORKFLOW_KEY, "n": _VERSION_NO}},
    ).first()
    state = existing[0] if existing is not None else None
    if existing is not None and state == "draft" and str(existing[1]) != _SYSTEM_USER:
        # A person (the Configurator) already made a draft with this number: loading the release into it would
        # overwrite their work and publish it. The revision records itself; nothing is loaded.
        log.error(
            "workflow_release_skipped release=%s reason=draft_not_ours workflow=%s version=%s "
            "remedy=delete_or_renumber_the_draft_then_run_the_retry_job",
            _RELEASE,
            _WORKFLOW_KEY,
            _VERSION_NO,
        )
        return
    if state in ("published", "retired"):
        log.warning(
            "workflow_release_skipped release=%s reason=already_%s workflow=%s version=%s",
            _RELEASE,
            state,
            _WORKFLOW_KEY,
            _VERSION_NO,
        )
        return

    # An existing admin (role portal.admin) approves the version: no user is created. The earliest active
    # one, so the same person is chosen on every run. None -> the migration fails and nothing is recorded.
    # A revoked assignment or a deactivated role (SOFTDEL_0001) no longer qualifies; a database that has not
    # reached that revision yet has no such columns, so the filter is added only where they exist.
    soft_deleted = any(
        column["name"] == "is_active"
        for column in sa.inspect(bind).get_columns("user_group", schema="onboard")
    )
    # one, so the same person is chosen on every run. None -> the release is skipped: the error below is logged, nothing is loaded, and the revision still records itself (run-job.sh warns; the retry Job loads it).
    approver = bind.execute(
        sa.text(
            "SELECT u.uid FROM onboard.\\"user\\" u JOIN onboard.user_group ug ON ug.user_uid = u.uid "
            "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
            "WHERE g.group_name = 'portal.admin' AND u.user_type = 'internal' AND u.status = 'active' "
            + ("AND ug.is_active AND g.is_active " if soft_deleted else "")
            + "ORDER BY u.created_at, u.uid LIMIT 1"
        )
    ).scalar_one_or_none()
    if approver is None:
        # Not an exception: it would roll back the whole upgrade (the password-login tables included) and stop every
        # deploy of the environment. The revision records itself; the Job's log carries this line (run-job.sh raises
        # it as a warning) and infra/devops/jobs/workflow-release-retry.yaml loads the release once an admin exists.
        log.error(
            "workflow_release_skipped release=%s reason=no_approver workflow=%s version=%s "
            "retry_from={down_revision}",
            _RELEASE,
            _WORKFLOW_KEY,
            _VERSION_NO,
        )
        return

    _restore_system_user(bind)

    scripts = sorted(_FOLDER.glob("*.sql"))
    if not scripts:
        raise RuntimeError(f"No scripts in {{_FOLDER}}: the release {{_RELEASE}} cannot be loaded.")
    count = 0
    for script in scripts:
        for statement in _statements(script.read_text(encoding="utf-8")):
            # exec_driver_sql: the text is sent as it is (no :name parameters, no % escaping).
            bind.exec_driver_sql(statement.replace("__RELEASE_APPROVER__", str(approver)))
            count += 1

    retired = 0
    if _REPLACES is not None:
        retired = bind.execute(
            sa.text(
                "UPDATE config.workflow_version v SET status = 'retired', updated_by = :u "
                "FROM config.workflow w WHERE w.uid = v.workflow_uid AND w.workflow_key = :k "
                "AND v.version_no = :r AND v.status = 'published'"
            ),
            {{"u": _SYSTEM_USER, "k": _WORKFLOW_KEY, "r": _REPLACES}},
        ).rowcount
    log.info(
        "workflow_release_applied release=%s approver=%s scripts=%s statements=%s workflow=%s version=%s retired_version=%s retired=%s",
        _RELEASE,
        approver,
        len(scripts),
        count,
        _WORKFLOW_KEY,
        _VERSION_NO,
        _REPLACES,
        retired,
    )


def downgrade() -> None:
    log.warning(
        "workflow_release_downgrade_ignored release=%s reason=published_version_cannot_be_withdrawn",
        _RELEASE,
    )
'''


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Freeze the local workflow scripts into a release revision."
    )
    parser.add_argument("--workflow", required=True, help="workflow key, e.g. onboarding_v2")
    parser.add_argument("--version", required=True, type=int, help="version_no the scripts build")
    parser.add_argument(
        "--name", required=True, help="folder and revision name, e.g. onboarding_v2_2"
    )
    parser.add_argument(
        "--replaces", type=int, help="retire this version (a fix in the same sprint)"
    )
    parser.add_argument("--note", default="", help="one line for the revision's description")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument(
        "--allow-updates",
        action="store_true",
        help="accept UPDATE/DELETE statements in the scripts (they are listed in the revision)",
    )
    args = parser.parse_args(argv)
    folder, revision_file = generate(
        workflow_key=args.workflow,
        version=args.version,
        name=args.name,
        replaces=args.replaces,
        note=args.note,
        source=args.source,
        allow_updates=args.allow_updates,
    )
    print(f"frozen scripts: {folder}")
    print(f"revision:       {revision_file}")
    print("Review both, run the migration tests, then commit them together.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
