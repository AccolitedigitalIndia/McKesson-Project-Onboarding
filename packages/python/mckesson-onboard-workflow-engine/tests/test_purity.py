"""The library does no input or output.

The controller is a pure function: the same snapshot, state, time and rule evaluator always give
the same Decision. So no module under src/ may import a database driver, an HTTP client, a thread
or process primitive, the clock or a random source, and none may read the time or make a random id.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "workflow_engine"

FORBIDDEN_MODULES = {
    # databases
    "sqlalchemy", "asyncpg", "psycopg", "psycopg2",
    # the network
    "httpx", "requests", "aiohttp", "urllib3", "socket", "fastapi", "starlette", "uvicorn",
    # processes, threads, the event loop
    "subprocess", "threading", "multiprocessing", "asyncio",
    # the clock and randomness
    "time", "random", "secrets",
    # the environment and the file system
    "os", "pathlib",
}  # fmt: skip

# a call that reads the time or makes a random id, spelled as module.function or Class.function
FORBIDDEN_CALLS = {
    ("datetime", "now"), ("datetime", "utcnow"), ("datetime", "today"), ("date", "today"),
    ("uuid", "uuid4"), ("uuid", "uuid1"), ("uuid", "uuid7"),
}  # fmt: skip


def violations(source: str, name: str = "<module>") -> list[str]:
    """What a module does that a pure library must not."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [
                f"{name}: imports {a.name}"
                for a in node.names
                if a.name.split(".")[0] in FORBIDDEN_MODULES
            ]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            if node.module.split(".")[0] in FORBIDDEN_MODULES:
                found.append(f"{name}: imports from {node.module}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            owner = node.func.value
            if isinstance(owner, ast.Name) and (owner.id, node.func.attr) in FORBIDDEN_CALLS:
                found.append(f"{name}: calls {owner.id}.{node.func.attr}()")
    return found


def test_no_module_does_input_or_output() -> None:
    modules = sorted(SRC.rglob("*.py"))
    assert modules, "no modules found: the path to src is wrong"
    problems = [
        p
        for path in modules
        for p in violations(path.read_text(encoding="utf-8"), path.relative_to(SRC).as_posix())
    ]
    assert problems == []


def test_the_check_itself_catches_what_it_should() -> None:
    assert violations("import sqlalchemy") == ["<module>: imports sqlalchemy"]
    assert violations("from httpx import Client") == ["<module>: imports from httpx"]
    assert violations("import datetime\nx = datetime.now()") == ["<module>: calls datetime.now()"]
    assert violations("import uuid\nx = uuid.uuid4()") == ["<module>: calls uuid.uuid4()"]
    assert violations("from datetime import datetime, timedelta\nx = timedelta(days=1)") == []
    assert violations("from . import sibling") == []
