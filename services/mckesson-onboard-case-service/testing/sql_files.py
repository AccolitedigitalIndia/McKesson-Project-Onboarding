"""Reading the workflow runner's insert scripts (itests/db)."""

from __future__ import annotations

from pathlib import Path

# The reference data and the published V2 workflow are the workflow runner's seed scripts: one
# copy, read from there (a case needs a published workflow version to start on).
SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2] / "mckesson-onboard-workflow-runner" / "itests" / "db"
)


def v2_scripts() -> list[Path]:
    """The V2 workflow: its definition, then its publication."""
    return sorted((SCRIPTS_DIR / "v2").glob("*.sql"))


def scripts() -> list[Path]:
    """The insert scripts, in the order they have to run (their names start with a number)."""
    return sorted(SCRIPTS_DIR.glob("*.sql"))


def statements(sql: str) -> list[str]:
    """Split a script into its statements.

    A statement ends at a semicolon that is not inside a quoted string. A `--` comment runs to the
    end of the line, but only outside a string: the markup of a rule is a string, and its YAML front
    matter has lines that start with `---`. Each statement is run on its own, because a driver such
    as asyncpg does not accept several commands in one call.
    """
    out: list[str] = []
    current: list[str] = []
    quoted = False
    i = 0
    while i < len(sql):
        char = sql[i]
        if quoted:
            current.append(char)
            if char == "'":
                quoted = False  # a doubled quote closes and reopens the string, which is right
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
