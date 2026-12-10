"""Calls the REAL NPI Registry through the executor and checks what comes back and what is archived.

    cd packages/python/mckesson-onboard-thirdparty-client
    poetry run python scripts/npi_smoke.py [archive-folder]

The archive is the local folder sink (the stand-in for cold storage), default `logs/thirdparty-
archive`. Exit status is 0 only when every call returned the expected status and result count and
its archive file exists and holds the same body the caller received.

The script (not the framework) parses the body here, to check the answers; the executor never does.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from thirdparty_client import (
    LocalFileSink,
    ThirdPartyError,
    ThirdPartyExecutor,
    ThirdPartyService,
)
from thirdparty_client.sinks import blob_path

# (label, service, context, expected result_count, first NPI expected in the answer or None)
CASES: list[tuple[str, ThirdPartyService, dict[str, Any], int, str | None]] = [
    ("lookup 1467949560", ThirdPartyService.NPI_LOOKUP, {"npi": "1467949560"}, 1, "1467949560"),
    ("lookup 1427907088", ThirdPartyService.NPI_LOOKUP, {"npi": "1427907088"}, 1, "1427907088"),
    ("lookup 1750688206", ThirdPartyService.NPI_LOOKUP, {"npi": "1750688206"}, 1, "1750688206"),
    (
        "lookup 1234567893 (valid, unassigned)",
        ThirdPartyService.NPI_LOOKUP,
        {"npi": "1234567893"},
        0,
        None,
    ),
    (
        "search Smith / OH / NPI-1 / limit 3",
        ThirdPartyService.NPI_SEARCH,
        {"last_name": "Smith", "state": "OH", "enumeration_type": "NPI-1", "limit": 3},
        3,
        None,
    ),
]


async def main(folder: Path) -> int:
    sink = LocalFileSink(folder)
    executor = ThirdPartyExecutor(sink=sink)
    failures = 0
    try:
        for label, service, context, expected_count, expected_npi in CASES:
            try:
                result = await executor.execute(service, context)
            except ThirdPartyError as exc:
                print(f"ERROR {label}: {type(exc).__name__}: {exc}")
                print("      The registry could not be reached (DNS, proxy or VPN?). Not a result.")
                return 2
            problems: list[str] = []
            if result.status_code != 200:
                problems.append(f"status {result.status_code}")
            data = json.loads(result.body)
            count = data.get("result_count")
            if count != expected_count:
                problems.append(f"result_count {count} (wanted {expected_count})")
            if expected_npi and data["results"][0]["number"] != expected_npi:
                problems.append("wrong NPI in the answer")

            # The archive file must exist, be named by the response id, and hold the same answer.
            # The call time is in the record only, so find the file by the response id.
            matches = list(folder.rglob(f"*-{result.response_id}.json"))
            if len(matches) != 1:
                problems.append(f"archive file not found ({len(matches)} matches)")
            else:
                stored = json.loads(matches[0].read_text(encoding="utf-8"))
                if stored["response"]["body"] != data:
                    problems.append("archived body differs from the one returned")
                if stored["response_id"] != result.response_id:
                    problems.append("archived response id differs")
                if blob_path(stored) != matches[0].relative_to(folder).as_posix():
                    problems.append("archive path is not the blob path")

            status = "OK  " if not problems else "FAIL"
            print(
                f"{status} {label:<42} http={result.status_code} count={count} "
                f"attempts={result.attempts} id={result.response_id}"
            )
            if matches:
                print(f"       archived: {matches[0].relative_to(folder).as_posix()}")
            for problem in problems:
                print(f"       problem: {problem}")
            failures += bool(problems)
    finally:
        await executor.aclose()
    print(f"\n{len(CASES) - failures} of {len(CASES)} checks passed; archive folder: {folder}")
    return 1 if failures else 0


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("logs/thirdparty-archive")
    sys.exit(asyncio.run(main(target)))
