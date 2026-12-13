# okta-client

Shared client for the Okta **Users API**, used by services that provision people in Okta
(today: `services/mckesson-onboard-invitation-service`).

```python
from okta_client import OktaUsersApiClient

okta = OktaUsersApiClient.from_config(
    org_url="https://<org>.okta.com",
    api_token=token,  # static SSWS token, local development only; never logged
    response_log_file="logs/okta-responses.log",  # optional
)
user_id = await okta.create_staged_user(email=..., first_name=..., last_name=...)  # STAGED
await okta.activate_and_send_email(user_id)  # Okta emails the activation link (PROVISIONED)
await okta.resend_activation(user_id)  # for a user that is already PROVISIONED
await okta.get_user(login)  # {"id", "status"}
```

The activation token/link in Okta's response is discarded.

## Authentication

Give exactly one of `api_token` (a static SSWS admin token, local development only) or
`token_provider` (an OAuth service app, what deployed services use):

```python
import httpx
from okta_client import OktaOAuthTokenProvider, OktaUsersApiClient

provider = OktaOAuthTokenProvider(
    httpx.AsyncClient(),
    org_url="https://<org>.okta.com",
    client_id="<service app client id>",
    private_key=pem_or_jwk,  # the secret; read it from Key Vault, never log it
    scopes=["okta.users.manage"],
)
okta = OktaUsersApiClient.from_config(org_url="https://<org>.okta.com", token_provider=provider)
```

The provider signs a short-lived client assertion (`private_key_jwt`), trades it at
`<org>/oauth2/v1/token` for an access token limited to the granted scopes, caches it and renews it
shortly before it expires. A 401 drops the cached token and retries the call once. The Okta app must
be an API Services app with Public key / Private key authentication and DPoP off. A token that
cannot be obtained raises `OktaTokenError` (`retryable` tells an outage from refused credentials).

## Retries and errors

Every call goes through one method, so every call gets the same handling.

**Retried** (up to `max_retries` times, waiting between tries):

| What happened | Wait |
|---|---|
| HTTP 429 (rate limit) | Okta's `Retry-After`, else `X-Rate-Limit-Reset`, else exponential back-off |
| HTTP 500, 502, 503, 504 | exponential back-off (`base_delay` * 2^n, up to `max_delay`, with jitter) |
| Timeout, dropped or refused connection | exponential back-off |

The defaults are 3 retries and at most 10 s of waiting in total (`RetryPolicy`). A wait that would
go past the total is not started: Okta asking for 60 s fails at once instead of hanging a request.
A POST is retried too. If a create timed out but Okta did create the user, the retry answers
"already exists" (`OktaUserExistsError`), which callers already handle by looking the user up.

```python
from okta_client import OktaUsersApiClient, RetryPolicy

okta = OktaUsersApiClient.from_config(
    org_url=..., api_token=..., retry=RetryPolicy(max_retries=5, max_total_wait=20.0)
)
```

**Not retried**: fails at once with an `OktaError` carrying `status_code`, Okta's `code` and
`request_id` (Okta's `X-Okta-Request-Id`, what Okta support asks for).

| Error | When |
|---|---|
| `OktaRateLimitError` | still 429 after the retries, or the wait would exceed the budget |
| `OktaUnavailableError` | still 5xx, or Okta unreachable, after the retries (a call that is never repeated fails at its single attempt, as `OktaOutcomeUnknownError`) |
| `OktaOutcomeUnknownError` (an `OktaUnavailableError`) | a call that is never repeated (activate, reactivate) was answered 5xx or lost its reply: Okta may have acted, so check before sending again |
| `OktaAuthError` | 401: the API token (or OAuth access token) is missing, wrong or expired |
| `OktaUserExistsError` | 400, the login already exists |
| `OktaError` | anything else (other 400, 403, 404, ...) |

All are subclasses of `OktaError`, so `except OktaError` still catches everything.

Each retry logs `okta_request_retry` (method, endpoint template, retry number, `delay_ms`, status,
Okta error code). Every attempt is also written to the response log and the exchange archive.

## Okta response log

Every call is logged (structlog event `okta_response`: method, endpoint template, status, duration
and, on an error, Okta's error code and summary). Pass `response_log_file` to also keep a rotating
JSON-lines file. Never logged: the API token, bodies, activation links, user ids or emails.

## Exchange archive (audit copy of request and response)

Pass `exchange_sink=` to `from_config` (any object with `submit(record: dict) -> None`) and it
receives one record per Okta call: method, URL, headers, JSON bodies, status, duration, the
caller's `request_id` and, when Okta was unreachable, the error class. Secrets are masked (`***`)
by `okta_client.redaction`: the Authorization header, cookies, and any token, password,
activation-link or recovery-answer field. The URL is masked by `mask_url`: the login after
`/users/` becomes `{login}` (an Okta id stays) and every query value except `activate`, `sendEmail`,
`limit` and `after` is `***`; `Location` and `Link` headers get the same treatment.
The record still contains the invitee's email and name, because they are in the bodies.
A sink that raises is logged (`okta_exchange_archive_failed`) and ignored; it never fails a call.
`services/mckesson-onboard-invitation-service` ships a sink that writes the records to Azure Blob cold storage.

## Develop

```bash
poetry install
poetry run pytest
```

## Cold-storage archive of every call (automatic)

A service turns it on with one call at startup and one at shutdown:

```python
archive = start_exchange_archive_from_env()  # okta_client.archive_setup; None when off
...
if archive is not None:
    await archive.aclose()
```

From then on every `httpx` call to Okta (`*.okta.com`, `*.oktapreview.com`, `*.okta-emea.com`, the
hosts of `OKTA_ORG_URL` / `OKTA_ADMIN_ORG_URL` / `OKTA_ISSUER`) and to any host in
`OKTA_ARCHIVE_EXTRA_HOSTS` is copied, secrets masked, to Azure Blob (Cold tier), by whichever client
makes it. A new API needs only its host added to that setting. Settings: `OKTA_ARCHIVE_ENABLED`,
`OKTA_ARCHIVE_ACCOUNT_URL`, `OKTA_ARCHIVE_CONTAINER` (required, no default), `OKTA_ARCHIVE_BLOB_TIER`
(default Cold), `OKTA_ARCHIVE_QUEUE_SIZE`, `OKTA_ARCHIVE_MASK_PII` (default true: emails, names and phones in bodies are `***`), `OKTA_ARCHIVE_EXTRA_HOSTS`. Each record carries the
`service` (from `SERVICE_NAME`) that made the call. A service that enables it installs this package
with the `archive` extra (Azure SDK); it is imported only when the archive is on.

Under the hood: `exchange_capture` (the process-wide `httpx` hook), `blob_archive` (the uploader),
`archive_setup` (the env-driven starter). A client that also has an explicit `exchange_sink` is not
recorded twice. Not covered: `requests`/`aiohttp` callers and calls the browser makes to Okta.
