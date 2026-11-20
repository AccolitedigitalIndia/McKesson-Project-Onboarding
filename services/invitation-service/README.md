# invitation-service

Internal service (behind a BFF): given an email address, creates the user in **Okta** as `STAGED`, activates it so Okta sends its invitation ("welcome aboard") email, and records the person in `onboard.user` with status `invited`. When the person creates their account and signs in to the customer app, the row becomes `active`.

There is no table of its own: it writes to the shared `onboard` schema (`onboard.user` + `onboard.user_addon_info`) in the McKesson database. The schema and its migrations live in `packages/python/db-migrations`.

## API

`POST /invitations` — body `{ "email": "dr.patel@example.com", "first_name"?: "...", "last_name"?: "..." }`

`first_name` / `last_name` are optional: Okta's default user schema requires them, so they default to the email's local part and `Invitee`.

| Status | Meaning                                                                                       |
| ------ | --------------------------------------------------------------------------------------------- |
| 201    | Invitation sent. Body: `{ uid, email, status: "invited", created_at }`                        |
| 401    | `INTERNAL_API_KEY` is set and `X-API-Key` is missing or wrong                                 |
| 409    | The person already has an account, or the address belongs to an Okta user in another state    |
| 422    | Invalid email                                                                                 |
| 502    | An Okta call failed. Re-send the same request; it resumes where it stopped                    |

`GET /health` (readiness, checks the database) and `GET /livez`.

## Flow

1. Okta `POST /api/v1/users?activate=false` — user is `STAGED` in Okta.
2. Okta `POST /api/v1/users/{id}/lifecycle/activate?sendEmail=true` — invitation email sent (Okta status `PROVISIONED`).
3. `onboard.user` row created with `status = invited` (type `external`, tenant `UNASSIGNED` for now), plus `user_addon_info` with the Okta login and status.
4. The invitee creates their Okta account and signs in to the customer app. `bff-customer` (`GET /me`, right after login) turns the row `active` and records their Okta account.

Nothing is written to the database until the email has gone out, and Okta is looked up by login. A retry after a failure adopts the Okta user the failed attempt created (`STAGED`: activate; `PROVISIONED`: re-send the email), so there are no duplicate Okta users or rows. An address that is already `active` answers 409.

The email's wording is Okta's **User Activation** template (Okta Admin → Customizations → Emails), not rendered by this service.

## Statuses (`onboard.user.status`)

`invited` (email sent, no account yet) → `active` (account created). `disabled` is set by the user-service and is never reversed by sign-in.

## Okta credentials

`OKTA_ORG_URL` and `OKTA_API_TOKEN` come **only** from Azure Key Vault, secrets `BFF-EXT-OKTA-API-URL` and `BFF-EXT-OKTA-API-TOKEN` (vault `KEY_VAULT_URL`, default the dev vault). They are never read from the environment or `.env`; a missing secret stops the service at startup. Sign in with `az login` locally; deployed, use a managed identity with `Key Vault Secrets User`.

## Run

```bash
cp .env.example .env        # DATABASE_URL (McKessonDb)
node ../../scripts/db-migrate.js   # from the repo root: node scripts/db-migrate.js
az login
pnpm dev                    # http://localhost:8007
```

```bash
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/mckesson_test poetry run pytest
```

Unit tests run without a database. Integration tests (PostgreSQL, Okta mocked with `httpx.MockTransport`) skip when `TEST_DATABASE_URL` is unset; the database name must contain `test`, since they delete rows from `onboard.user`.
