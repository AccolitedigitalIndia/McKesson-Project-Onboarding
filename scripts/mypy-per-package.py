"""Groups staged .py files by nearest pyproject.toml and runs mypy per group."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def find_package_root(filepath: str) -> Path | None:
    current = Path(filepath).resolve().parent
    while current != current.parent:
        if (current / "pyproject.toml").exists():
            return current
        current = current.parent
    return None


def main() -> int:
    py_files = [f for f in sys.argv[1:] if f.endswith(".py")]
    if not py_files:
        return 0

    groups: dict[Path, list[str]] = {}
    for f in py_files:
        root = find_package_root(f)
        if root is None:
            continue
        groups.setdefault(root, []).append(f)

    failed = False
    for pkg_root, files in groups.items():
        print(f"mypy: {pkg_root} ({len(files)} files)")
        try:
            result = subprocess.run(
                ["python", "-m", "mypy", *files],
                cwd=str(pkg_root),
                env={**os.environ},
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                if "No module named mypy" in result.stderr:
                    print("  mypy not installed — skipping (run `poetry install` to enable)")
                else:
                    print(result.stdout, end="")
                    print(result.stderr, end="")
                    failed = True
        except FileNotFoundError:
            print("  python not found — skipping mypy")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
