# invitation-service

Internal service (behind a BFF): given an email address, it records the person as an `invited` user **through the user-service** and has **Okta** send them the invitation ("welcome aboard") email. When the person creates their account and signs in to the customer app, their user becomes `active`.

This service has **no database and no user repository**. `onboard.user` belongs to the user-service; this service calls its HTTP API (`USER_SERVICE_URL`). The Okta calls go through the shared `packages/python/mckesson-onboard-okta-client` package.

## API

`POST /invitationService` — body `{ "email": "dr.patel@example.com", "tenant_uid": "<tenant uuid>" | "tenant_code": "PATEL_OPHTHALMOLOGY", "is_primary"?: false, "first_name"?: "...", "last_name"?: "..." }`

The customer tenant is **required**, by `tenant_uid` (uid) **or** `tenant_code` — exactly one. A request with neither, or with both, answers 422 before anything is recorded or sent (there is no default tenant). The user-service resolves the code and checks the tenant: it must be an existing **external** tenant; an unknown code or any other tenant answers 422 and nothing is sent to Okta.

`is_primary` (default `false`) is stored as `user_addon_info.is_primary`.

Inviting an address that is already `invited` sends the email again and keeps the tenant and `is_primary` it already has; if the new request asks for a different tenant (compared only when sent as `tenant_uid`) or `is_primary`, the difference is ignored and a `invitation_resend_changes_ignored` warning is logged.

**Repeats (`Idempotency-Key`).** `POST /invitationService` and `POST /invitationService/resend` take an optional `Idempotency-Key` header (1 to 200 characters; the workflow runner sends its outbox row's key). After a call with a key has sent the email, the same key for the same address sends nothing more and answers as the first call did (202 `accepted` with `X-Address-Had-Account: false`, or the user for a resend, even if they have signed in since). So a caller that lost the answer, or failed while saving it, can repeat the request, as the first invitation or as a resend, without a second email. A failed attempt is not remembered, so repeating it runs again; the same key for another address is 422 `idempotency_key_reused`. Entries last 24 hours (at most 10,000). **The memory is in the process:** a restart forgets it and a repeat that reaches another replica is not recognised, so keep one replica until it moves to a shared store (`app/idempotency.py`). Without the header every call sends, as before.

`first_name` / `last_name` are optional: Okta's default user schema requires them, so they default to `Test` and `User` (a placeholder for now). The workflow runner sends the contact's name (the one Step 1 recorded) on the first invitation and on a resend; on a resend it is used only if the Okta user has to be made again. When given, each is at most 50 characters (Okta's limit) of letters, spaces and `' - . ,`; anything else is refused with 422 before anything is recorded.

| Status | Meaning                                                                                                        |
| ------ | -------------------------------------------------------------------------------------------------------------- |
| 201    | Invitation sent. Body: `{ uid, email, tenant_uids, status: "invited", created_at }`                              |
| 401    | `X-API-Key` is missing or wrong, or no `INTERNAL_API_KEY` is configured (then every call is refused unless `ENVIRONMENT` is exactly `local`; the service does not start without a non-empty one in any other environment, and an unset `ENVIRONMENT` means production, so local development must set `ENVIRONMENT=local`) |
| 409    | The person already has an account, or the address belongs to an Okta user in another state                     |
| 422    | Invalid email or name; neither or both of `tenant_uid` / `tenant_code`; the tenant is not a customer tenant; or Okta refused the profile (`detail.code` `okta_validation_failed`, `detail.causes`) |
| 502    | `okta_unavailable` (retry), `okta_misconfigured` (this service's Okta credentials or scopes), `okta_request_failed` (anything else); or the user-service failed (retry) |
| 503    | `okta_rate_limited` (retry later) or `okta_user_limit_reached` (the Okta org is at its licensed active users; not retryable) |

An Okta failure's `detail` is `{ code, message, retryable, reference }`. `retryable` says whether sending the same request again can help (it resumes where it stopped); `reference` is the request id (also the `x-request-id` header) to find the log line, which holds Okta's error code and `okta_request_id`. Okta's own status and text are never passed through.

`GET /health` (readiness: 200 only while the user-service answers its `/ready`) and `GET /livez`.

`ENABLE_DOCS=true` exposes `/docs` and `/openapi.json` without authentication: it must not be set outside local development.

## Flow

1. user-service `GET /users?email=…&user_type=external` — is this address already a user?
2. user-service `POST /users` with `status: "invited"` — the person is recorded. The user-service enforces the rules: the tenant must be a customer tenant, and there is one external user per email (409 `email_conflict`).
3. Okta `POST /api/v1/users?activate=false` — user is `STAGED` in Okta.
4. user-service `PATCH /users/{uid}/okta` — `okta_user_id`, `okta_status` (`STAGED`) and `okta_created_at` are stored on `user_addon_info`. This happens before the email, so a failure answers 502 and a retry is safe.
5. Okta `POST /api/v1/users/{id}/lifecycle/activate?sendEmail=true` — invitation email sent (Okta status `PROVISIONED`).
6. user-service `PATCH /users/{uid}/okta` again with `okta_status: PROVISIONED`. The email is already sent, so a failure here is only logged (`okta_details_update_failed`). `sync_state` stays `pending`.
7. The invitee creates their Okta account and signs in to the customer app. `bff-customer` (`GET /me`, right after login) turns the user `active`.

The person is recorded first so a bad tenant is rejected before any email is sent. If an Okta call then fails, the user stays `invited` and the answer is 502; sending the same request again resumes: it finds the `invited` user and the Okta user the failed attempt created (`STAGED`: activate; `PROVISIONED`: re-send the email). Requests for one address run one at a time within a process, so two simultaneous requests don't send two emails.

The email's wording is Okta's **User Activation** template (Okta Admin → Customizations → Emails), not rendered by this service.

## Statuses (`onboard.user.status`)

`invited` (email requested, no account yet) → `active` (account created). `disabled` is set by the user-service and is never reversed by sign-in.

## Okta credentials

Only the Okta **secret** comes from Azure Key Vault (vault `KEY_VAULT_URL`, default the dev vault): the OAuth private key, or, for the local-only static token method, the token and org URL. Non-secret settings (`OKTA_ORG_URL`, `OKTA_CLIENT_ID`, `OKTA_KEY_ID`) are plain configuration in the environment. The secrets are never read from the environment or `.env` (except the local shortcut below); a missing required secret stops the service at startup. Sign in with `az login` locally; deployed, use a managed identity with `Key Vault Secrets User`.

The service authenticates to Okta one of two ways (there is no setting for it: `oauth` when `OKTA_CLIENT_ID` is set or `ENVIRONMENT` is not `local`, otherwise `ssws`):

| Method | Secrets read | Use |
| --- | --- | --- |
| `oauth` | `BFF-EXT-OKTA-PRIVATE-KEY` only; `OKTA_ORG_URL`, `OKTA_CLIENT_ID` and the optional `OKTA_KEY_ID` are plain configuration | **Deployed.** An Okta API service app with a private key. The service signs a short-lived client assertion, trades it at `<org>/oauth2/v1/token` for an access token limited to the granted scopes (default `okta.users.manage`, set `OKTA_SCOPES`), and sends it as `Authorization: Bearer`. The token is cached and refreshed shortly before it expires. |
| `ssws` | `BFF-EXT-OKTA-API-URL`, `BFF-EXT-OKTA-API-TOKEN` | **Local development only.** A static admin API token. The service refuses it when `ENVIRONMENT` is anything but `local`: `dev` and `development` are deployed environments and use the OAuth service app. A credential in an environment variable (`OKTA_API_TOKEN`, `OKTA_PRIVATE_KEY`) skips Key Vault only when `ENVIRONMENT=local`. |

Okta setup for `oauth` (once per org): Applications > Create App Integration > **API Services**; client authentication **Public key / Private key** (add the key, note its id); **Require DPoP header** on or off to match `OKTA_DPOP_ENABLED` (default `false`: off, and QA overrides it with `true`; with `true` the service sends `Authorization: DPoP` plus a fresh proof signed with an in-memory key on every call, and a mismatch with the app is refused with a clear error); grant the Okta API scope(s) on the app; give the app a limited admin role (not Super Admin). Store the private key (a PEM, or the JWK JSON Okta shows when it generates the key; a JWK's `kid` is used when no key id is set) in Key Vault as `BFF-EXT-OKTA-PRIVATE-KEY`; set `OKTA_ORG_URL` and `OKTA_CLIENT_ID` (and `OKTA_KEY_ID` when the app has more than one key) in the environment. `OKTA_SIGNING_ALG` defaults to `RS256`.

Local shortcut (temporary, until Azure access): `OKTA_PRIVATE_KEY` (a PEM with `\n` for line breaks, or the JWK on **one line**: a multi-line value in `.env` is cut at the first line) or `OKTA_API_TOKEN` in the git-ignored `.env` skips Key Vault.

## Okta response log

Every Okta call is logged (status, and on an error Okta's error code and summary). Set `OKTA_RESPONSE_LOG_FILE` to also keep a rotating file. See `packages/python/mckesson-onboard-okta-client/README.md`.

### Okta exchange archive (Azure cold storage)

Set `OKTA_ARCHIVE_ENABLED=true`, `OKTA_ARCHIVE_ACCOUNT_URL` and `OKTA_ARCHIVE_CONTAINER` (there is
no default container name; it must be the container the platform created) to write every Okta
request and response as one JSON blob each, in the Cold tier, under `okta/yyyy/MM/dd/` (the date
and time of the Okta call). Secrets are masked; the stored URL has no personal data (a login in
the path is `{login}`, and query values other than flags and paging are `***`); emails and names in the bodies are
kept. Uploads are queued and happen in the background: a storage outage drops records but never
fails an invitation. Each drop is logged with a running `dropped_total`. Auth is the
running identity (workload identity on AKS, `az login` locally), which needs **Storage Blob Data
Contributor** on the container; no keys. Settings are in `.env.local` (and `.env.dev`).

The archive is automatic: it hooks `httpx` for the whole process (`okta_client.archive_setup`, shared with bff-customer),
so every call to Okta is stored, whichever client makes it (the Users API client, the OAuth token
request, or a client added later). Nothing is passed in per client. To archive another API, add its
host to `OKTA_ARCHIVE_EXTRA_HOSTS` (comma-separated, `*` wildcards allowed). Calls made with another
HTTP library (`requests`, `aiohttp`) or by the browser are not covered.

## Run

```bash
cp .env.local .env        # USER_SERVICE_URL (default http://localhost:8003)
node scripts/db-migrate.js  # from the repo root: the user-service's database
az login
pnpm dev                    # http://localhost:8007  (start the user-service on :8003 too)
```

```bash
poetry run pytest tests     # no database needed: the user-service and Okta are mocked
poetry run pytest itests    # opt-in end-to-end tests against real Azure storage (skipped by default)
```

## Factor reset on reactivation (`POST /invitationService/reset-factors`)

Body `{okta_user_id}`; 204 when done, 404 when Okta has no such user, Okta failures as for the
other routes. Removes every factor enrolled for that Okta account (Okta's
`lifecycle/reset_factors`). `bff-customer` calls it from its Okta event hook when a
deactivated customer is reactivated (MPL344-D1): Okta's deactivate removes the password but keeps
the passkey and email factors, so without the reset the person would get their old passkey back.
It cannot be done at deactivate: Okta answers 404 to every factor call on a deactivated user.
After it, the reactivation is a fresh set-up through the normal activation screens. Safe to repeat. Needs the
Okta service app scope `okta.users.manage`. Same protection as below: the shared key only.

## Password reset state (`POST /invitationService/recovery-state`)

Read-only: answers an account's Okta status, when its password last changed, and the Okta user id
(`sub`). The body names the account by `email` or by `okta_user_id`, exactly one (422 otherwise).
`bff-customer` uses it by email to close a password reset, and by Okta id in its Okta event hook,
to read the real status after an activation or a password change (MPL344-D1).

Security notes:

- It is protected only by the shared `INVITATION_SERVICE_API_KEY`, and it is **not rate limited**
  here. It must be reachable from the BFF only (internal network), never from the internet.
- It answers 404 for an address Okta does not know and 200 with the account state otherwise, so
  anyone holding the key can tell which addresses have accounts. The BFF's own `/auth/recovery/okta/start`
  gives the same kind of answer in `EXPLICIT` enumeration mode (existing behaviour).
