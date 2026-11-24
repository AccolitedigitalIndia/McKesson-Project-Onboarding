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

## Develop

```bash
poetry install
poetry run pytest
```
