# invitation-service

Internal service (behind a BFF): given an email address, creates the user in **Okta** as `STAGED`, records it in PostgreSQL, then activates the user so Okta sends its invitation ("welcome aboard") email.

## API

`POST /invitations` — body `{ "email": "dr.patel@example.com", "first_name"?: "...", "last_name"?: "..." }`

`first_name` / `last_name` are optional: Okta's default user schema requires them, so they default to the email's local part and `Invitee`.

| Status | Meaning                                                                                 |
| ------ | --------------------------------------------------------------------------------------- |
| 201    | Invitation sent. Body: `{ id, email, okta_user_id, status: "active", created_at, activated_at }` |
| 401    | `INTERNAL_API_KEY` is set and `X-API-Key` is missing or wrong                           |
| 409    | Already invited, or the address belongs to a non-staged Okta user                       |
| 422    | Invalid email                                                                           |
| 502    | An Okta call failed. Re-send the same request; it resumes where it stopped              |

Also: `GET /health` (readiness, checks the database) and `GET /livez`.

## Flow

1. Insert `invitations` row, `status = staged`.
2. Okta `POST /api/v1/users?activate=false` → `okta_user_id` saved (user is `STAGED` in Okta).
3. Okta `POST /api/v1/users/{id}/lifecycle/activate?sendEmail=true` → invitation email sent.
4. Row → `status = active`, `activated_at` set.

A row left `staged` means step 3 failed (or step 2, with an Okta user already adopted); re-POSTing retries only what is missing, so no duplicate Okta users. If Okta rejects creation, the row created in this request is removed.

The email's wording is Okta's **User Activation** template (Okta Admin → Customizations → Emails), not rendered by this service.

## Okta dev org

`https://integrator-7901579.okta.com` (the same tenant as `VITE_OKTA_ISSUER` in the web apps). Create an API token in Admin → Security → API → Tokens and put it in `.env` as `OKTA_API_TOKEN`. Never commit it.

## Run

```bash
cp .env.example .env        # then fill OKTA_API_TOKEN
docker compose up -d db     # Postgres on :5437 (+ invitations_test)
pnpm migrate                # alembic upgrade head
pnpm dev                    # http://localhost:8007
```

```bash
TEST_DATABASE_URL=postgresql://invitations:invitations@localhost:5437/invitations_test poetry run pytest
```

Unit tests run without a database; integration tests (Postgres, Okta mocked with `httpx.MockTransport`) skip when `TEST_DATABASE_URL` is unset.
