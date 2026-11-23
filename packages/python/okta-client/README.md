# okta-client

Shared client for the Okta **Users API**, used by services that provision people in Okta
(today: `services/invitation-service`).

```python
from okta_client import OktaUsersApiClient

okta = OktaUsersApiClient.from_config(
    org_url="https://<org>.okta.com",
    api_token=token,  # SSWS API token; never logged
    response_log_file="logs/okta-responses.log",  # optional
)
user_id = await okta.create_staged_user(email=..., first_name=..., last_name=...)  # STAGED
await okta.activate_and_send_email(user_id)  # Okta emails the activation link (PROVISIONED)
await okta.resend_activation(user_id)  # for a user that is already PROVISIONED
await okta.get_user(login)  # {"id", "status"}
```

Errors: `OktaError` (carries `status_code` and Okta's `code`), and `OktaUserExistsError` when the
login already exists. The activation token/link in Okta's response is discarded.

## Okta response log

Every call is logged (structlog event `okta_response`: method, endpoint template, status, duration
and, on an error, Okta's error code and summary). Pass `response_log_file` to also keep a rotating
JSON-lines file. Never logged: the API token, bodies, activation links, user ids or emails.

## Exchange archive (audit copy of request and response)

Pass `exchange_sink=` to `from_config` (any object with `submit(record: dict) -> None`) and it
receives one record per Okta call: method, full URL, headers, JSON bodies, status, duration, the
caller's `request_id` and, when Okta was unreachable, the error class. Secrets are masked (`***`)
by `okta_client.redaction`: the Authorization header, cookies, and any token, password,
activation-link or recovery-answer field. The record still contains the invitee's email and name.
A sink that raises is logged (`okta_exchange_archive_failed`) and ignored; it never fails a call.
`services/invitation-service` ships a sink that writes the records to Azure Blob cold storage.

## Develop

```bash
poetry install
poetry run pytest
```
