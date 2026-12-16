# mckesson-onboard-3party-integration-storage

Writes the request and response of every third-party API call to Azure Blob cold storage (ADR-0010 D8). It is the
sink for `integration_core`'s `ExchangeRecord`s (module `integration_storage`). It stores third-party API logs only; the
Okta archive stays in `mckesson-onboard-okta-client`.

```python
from integration_storage import start_integration_archive_from_env

config, archive = start_integration_archive_from_env()  # start-up, inside the running loop
transport = HttpTransport(http, adapter="npi", audit=config, sink=archive)
...
if archive is not None:
    await archive.aclose()  # shutdown: uploads what is queued
```

## How it works

`HttpTransport` hands one record per attempt to `BlobExchangeSink.record()`. The record already has secrets removed
and bodies redacted and capped (`integration_core.exchange`). Records go on a bounded queue and one background task
uploads them, so a vendor call never waits for storage and never fails because of it. A full queue or a failed
upload drops the record, logs `integration_archive_dropped` / `integration_archive_write_failed` and counts it in
`dropped`. Logs carry counts and the error class only.

Blob name: `{prefix}/{yyyy}/{MM}/{dd}/{adapter}/{operation}/{request id}-{random}-{attempt}.json`, written in the
configured tier (`Cold` by default), never overwritten.

## Settings (`INTEGRATION_AUDIT_*`, read by `integration_core.AuditConfig`)

Off unless `INTEGRATION_AUDIT_ENABLED=true`. When on, `INTEGRATION_AUDIT_ACCOUNT_URL`
(`https://<account>.blob.core.windows.net`) is required. Others: `_CONTAINER`, `_PATH_PREFIX`, `_STORE_BODIES`,
`_MAX_BODY_BYTES`, `_COLD_TIER` (`cool`/`cold`/`archive`), `_HOT_DAYS`, `_DELETE_AFTER_DAYS`. A bad value stops the start.

## What Azure must have

- A container for the logs, and `Storage Blob Data Contributor` on it for the service's workload identity. Auth is
  `DefaultAzureCredential`: no keys or connection strings.
- The lifecycle rule (move to a colder tier after `HOT_DAYS`, delete after `DELETE_AFTER_DAYS`) is applied by
  infrastructure from `AuditConfig.lifecycle_rule()`; the app only sets the starting tier.

## Not done yet

The runner does not call `start_integration_archive_from_env()` yet, no Helm values set the settings, and the
runner image does not install this package or the Azure SDK.
