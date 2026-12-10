# thirdparty-client

One generic way to ask a third-party service a question and keep the exchange. NPI Registry is the
first service; D&B Direct+ plugs into the same executor later.

Design: `docs/superpowers/specs/2026-12-10-thirdparty-npi-client-design.md`.

```python
import json

from thirdparty_client import ThirdPartyExecutor, ThirdPartyService, start_archive_from_env


async def main() -> None:
    archive = await start_archive_from_env()  # None unless THIRDPARTY_ARCHIVE_BACKEND is set
    executor = ThirdPartyExecutor(sink=archive.sink if archive else None)
    try:
        result = await executor.execute(ThirdPartyService.NPI_LOOKUP, {"npi": "1467949560"})
        # status_code, response_id and body (the raw bytes). The caller parses; the executor never does.
        data = json.loads(result.body)
        print(result.status_code, result.response_id, data["result_count"])
    finally:
        await executor.aclose()
        if archive:
            await archive.aclose()  # drains the queue first
```

In `bff-customer` none of this is written by hand: `app.thirdparty` builds the executor at start-up
and `Depends(get_thirdparty_executor)` hands it to a route or workflow action.

## Services

| Service | Context | Request |
|---|---|---|
| `NPI_LOOKUP` | `{"npi": "1467949560"}`: 10 digits, starts 1 or 2, check digit valid | `GET /api/?version=2.1&number=...` |
| `NPI_SEARCH` | `last_name`, `first_name`, `organization_name`, `taxonomy_description`, `postal_code`, `city`, `state`, `enumeration_type` (`NPI-1`/`NPI-2`), `limit` (1-200), `skip` (0-1000). At least one of the first five is required | `GET /api/?version=2.1&...` |

A bad context raises `ContextError` before anything is sent. NPPES answers bad input with HTTP 200 and
an `Errors` array: that is returned like any other body, for the caller to read.

To add a service: an enum member, a context model in `contexts.py`, an entry in `SERVICES`
(`services.py`). Authentication implemented: `none`, `basic`, `api_key` (credentials by reference,
`THIRDPARTY_<REF>_USERNAME|PASSWORD|API_KEY`). OAuth client credentials (D&B) and mTLS are not built.

## What the executor does and does not do

- An HTTP status is **returned**, never raised. `ThirdPartyUnavailable` means no response at all.
- Retries `GET` only, on transport errors and 429/502/503/504: 3 attempts, 0.5 s doubling to 4 s with
  jitter, `Retry-After` honoured up to 10 s. Other 4xx are never retried.
- 10 s timeout, 5 s connect, body abandoned at 5 MiB (`ThirdPartyResponseTooLarge`), no redirects.
- Logs ids, service, status, attempts and duration. Never the NPI, names, URLs, headers or bodies.

## The archive

Every call writes one JSON record (`schema: 1`): request (method, URL, masked headers), response
(status, masked headers, body), attempts, duration, `response_id`, the `request_id` of the logging
context. Authorization, cookies, secret-named headers, query values and JSON keys are `***`.
Personal data is **not** masked: NPI data is public and a masked audit copy is useless.

`response_id` is a UUID returned to the caller (also when archiving is off) and is the last part of
the blob name: `thirdparty/{service}/{yyyy}/{MM}/{dd}/{HHmmssSSS}-{response_id}.json`.

| Setting | Meaning |
|---|---|
| `THIRDPARTY_ARCHIVE_BACKEND` | `off` (default), `local`, `azure` |
| `THIRDPARTY_ARCHIVE_LOCAL_DIR` | folder for `local` (default `logs/thirdparty-archive`); `ENVIRONMENT=local` only |
| `THIRDPARTY_ARCHIVE_ACCOUNT_URL` | `https://<account>.blob.core.windows.net` (azure) |
| `THIRDPARTY_ARCHIVE_CONTAINER` | container (azure; no default) |
| `THIRDPARTY_ARCHIVE_BLOB_TIER` | `Hot`, `Cool`, `Cold` (default) |
| `THIRDPARTY_ARCHIVE_QUEUE_SIZE` | records held while uploading (default 1000) |

`azure` is `okta_client`'s Blob adapter under this package's names: a bounded queue and one uploader
task, so a call never waits for storage and never fails because of it; a full queue or a failed
upload drops the record and logs `thirdparty_archive_dropped` / `thirdparty_archive_write_failed`
with a running count. Auth is `DefaultAzureCredential` (managed identity; `az login` locally); the
identity needs `Storage Blob Data Contributor` on the container. A bad setting stops the service
from booting.

**Not yet exercised against real Azure:** no storage account is reachable from the development
account. The azure backend is tested against a fake container (and the underlying adapter against a
fake Blob REST server in `okta-client`). `local` writes the same paths to a folder.

## Run it

```powershell
cd packages/python/mckesson-onboard-thirdparty-client
poetry install
poetry run pytest                     # unit tests, no network
poetry run pytest -m live             # the real registry (network)
$env:PYTHONPATH = "../mckesson-onboard-logging/src"
poetry run python scripts/npi_smoke.py logs/smoke-archive   # 3 lookups + 1 search, real registry
```

If the smoke script reports the registry could not be reached, check DNS or the VPN; the framework
retried three times first.
