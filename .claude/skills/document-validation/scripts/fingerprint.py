"""SHA-256 fingerprint of one or more files.

Usage:
    python fingerprint.py FILE [FILE ...]

Prints one JSON object: {"files": [{"file": "...", "fingerprint": "sha256:<hex>", "bytes": N}]}.
A file that cannot be read is reported with "error" and the exit code is 1.
Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

PREFIX = "sha256:"
_CHUNK = 1024 * 1024


def fingerprint_bytes(data: bytes) -> str:
    return PREFIX + hashlib.sha256(data).hexdigest()


def fingerprint_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return PREFIX + digest.hexdigest()


def main(argv: list[str]) -> int:
    if not argv or argv[0] in {"-h", "--help"}:
        print(__doc__)
        return 0 if argv else 2
    files = []
    failed = False
    for name in argv:
        path = Path(name)
        try:
            files.append(
                {
                    "file": path.name,
                    "fingerprint": fingerprint_file(path),
                    "bytes": path.stat().st_size,
                }
            )
        except OSError as exc:
            failed = True
            files.append({"file": path.name, "error": exc.strerror or "cannot read file"})
    print(json.dumps({"files": files}, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
