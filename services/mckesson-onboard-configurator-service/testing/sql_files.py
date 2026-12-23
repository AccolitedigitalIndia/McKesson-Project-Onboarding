"""Reading the insert scripts in the runner's itests/db (the seeds both services' tests use)."""

from __future__ import annotations

from pathlib import Path

# The seed scripts (customer types, data fields, adapters, the V2 workflow...) are shared with the
# workflow runner's integration tests: one copy, in the runner's ``itests/db``, until they move.
SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2] / "mckesson-onboard-workflow-runner" / "itests" / "db"
)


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
