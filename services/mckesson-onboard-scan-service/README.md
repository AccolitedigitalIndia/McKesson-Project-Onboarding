# scan-service

Scans an uploaded file with ClamAV and answers `clean` or `infected`. The customer API calls it for
every `POST /documents/upload`, after the type, size and magic-byte checks and before the file is
accepted.

```
customer API --POST /scan, X-API-Key--> scan-service --clamd INSTREAM :3310--> ClamAV
```

## Who may call it

Two layers, because ClamAV has no login of its own:

1. **Network**: ClamAV accepts connections only from the scan-service pods, and the scan-service only
   from the customer API pods (`NetworkPolicy`, `infra/devops/charts/onboarding/templates/scan.yaml`).
   Both Services are ClusterIP: no ingress. The cluster's network plugin must enforce NetworkPolicy.
2. **Identity**: `POST /scan` needs `X-API-Key` = `INTERNAL_API_KEY` (the same shared-interceptor pattern as
   the invitation-service). In every environment the service will not start without a key of 16 characters
   or more. The placeholder in `.env.local` is public and accepted only with `ENVIRONMENT=local`. Create a
   deployed one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

## What is refused besides a virus

ClamAV is configured (`AlertEncrypted`, `AlertExceedsMax`) to report a file it cannot look inside: a password
protected PDF or Office file, or one over its internal limits. These are answered `infected` with a
`Heuristics.*` signature, and the upload is refused.

## API

`POST /scan` (body = the raw file, `application/octet-stream`)

| Status | Meaning |
|---|---|
| 200 `{"status":"clean"}` / `{"status":"infected","signature":"..."}` | the verdict |
| 401 | missing or wrong key |
| 413 | file larger than `MAX_SCAN_BYTES` (or clamd's own limit, 25 MB by default) |
| 503 | ClamAV unreachable: **the file was not scanned**; the caller must refuse it |

`GET /health` (503 until ClamAV answers) and `GET /livez`.

## Settings

| Variable | Default | |
|---|---|---|
| `INTERNAL_API_KEY` | none | required, 16 characters or more |
| `CLAMD_HOST` / `CLAMD_PORT` | `localhost` / `3310` | |
| `CLAMD_TIMEOUT_SECONDS` | `30` | |
| `MAX_SCAN_BYTES` | 50 MB | keep at or above the largest upload an administrator can allow |

The customer API reads `SCAN_BACKEND` (`clamav`, or `fake` which only works with `ENVIRONMENT=local`),
`SCAN_SERVICE_URL`, `SCAN_SERVICE_API_KEY`, `SCAN_TIMEOUT_SECONDS`. Outside local it refuses to start
with `fake`. Without a scanner URL it still starts, and refuses (503) every upload it would have to store; a
file that is not stored (no document type and case) is let through unscanned.

## Run it locally

```powershell
Copy-Item .env.local .env   # the service reads .env (git-ignored); once
docker compose up -d        # ClamAV on 127.0.0.1:3310 (first start: a few minutes for the signatures)
pnpm dev                    # this service on :8011
```

No Docker? `python dev/fake_clamd.py` stands in for ClamAV on the same port. It only recognises the EICAR test
string; it proves the plumbing, not detection. Never use it outside a laptop.

In `apps/mckesson-onboard-bff-customer/.env` set `SCAN_BACKEND=clamav`, `SCAN_SERVICE_URL=http://localhost:8011`
(the default, `fake`, scans nothing), plus `SCAN_SERVICE_API_KEY` with the same value as `INTERNAL_API_KEY`. To see a refusal, upload a `.docx` (a zip file) that contains the harmless
[EICAR test string](https://www.eicar.org/download-anti-malware-testfile/): it is refused with `file_infected`.
A desktop antivirus may delete the test file as soon as you create it.

## Tests

`pnpm test` (no ClamAV needed) and `pnpm test:int` (needs the compose ClamAV; skipped otherwise).
