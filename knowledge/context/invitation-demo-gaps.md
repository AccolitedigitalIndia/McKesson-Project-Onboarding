# Invitation flow demo: what works and what is still open

The `demo` branch shows the customer invitation flow end to end in a dev Okta org.
This page lists what is proven and every known gap, so the demo can be explained honestly.

## What works

1. A staff member (or a script) calls `POST /invitationService` on the invitation-service with an
   email and, optionally, a `tenant_uid` (the customer the person belongs to).
2. The user-service records the person in `onboard.user` as `invited`, on that tenant.
3. The invitation-service creates the person in Okta (staged), then activates them, which makes
   Okta send its activation email.
4. The person sets a password, signs in on the common sign-in page (web-customer), and
   `bff-customer` flips the row to `active` on their first `GET /me`.
5. `GET /me` finds the person's customer from `onboard.user` and its tenant (see below) and the
   web app lands them on that customer.
6. Every step is logged with one request id (shared `onboard_logging`), with ids and no PII.

## How a person is tied to a customer

- Each customer has a tenant: `tenant_code` is the customer code without the `cust-` prefix,
  upper-cased with `_` for `-` (`cust-patel-ophthalmology` is tenant `PATEL_OPHTHALMOLOGY`).
  `apps/bff-customer/scripts/seed_customer_tenants.py` creates them from the `customers` table.
- `bff-customer` reads the user's tenant from `onboard.user` and matches it to the customer.
  The older `customer_users` lookup is still tried when `onboard` finds nothing.
- Tenants are not stored in Okta. Okta only holds the login, email, names and the `customer` group.

## Gaps

### Security and access

| Gap | Why it matters | Planned fix |
| --- | --- | --- |
| The invitation endpoint has no caller check. Locally it is open; elsewhere one shared `X-API-Key` protects it. | Only staff should be able to invite, and the service cannot tell who is calling. | A staff-only endpoint in `bff-internal` (Okta staff group check) that calls the service with the key. Isolate the service on the private network. |
| The Okta API token is a static admin (SSWS) token. | Long-lived, admin-level, one leak is serious. | Key Vault now, then an OAuth service app with narrow scopes and a limited admin role. |
| No staff-domain check on invitations. | A staff email can be invited as a customer, and a failed Okta call leaves an `invited` row behind (the person is recorded before Okta is called). | Reject staff domains up front; consider calling Okta first or cleaning up on failure. |

### Okta setup

| Gap | Why it matters | Planned fix |
| --- | --- | --- |
| The second factor is not enforced for customers. New users were not offered an email code. | The demo is password plus whatever the default policy asks. | Agree the authenticator and policy with the owner of the production Okta org. |
| The dev org imitates two orgs with one. A group rule adds everyone without the staff domain to `customer`. | Production has a separate customer org. Whether it is Okta Workforce or Auth0 is not confirmed; Auth0 would need code changes. | Confirm the production setup early. |
| Logout ends only the app session, not the Okta session. | After a customer logs out, signing in as staff in the same browser fails with "not assigned to this app". | Sign out through Okta's logout endpoint, store the ID token in the session, register sign-out redirect URIs. |
| The activation email lands on the Okta dashboard, not on our app. | The invitee has to be told where to go. | Customise the Okta activation email, or add a redirect step. |

### Data and flow

| Gap | Why it matters | Planned fix |
| --- | --- | --- |
| The tenant-to-customer link is a naming convention, not a real reference. | A typo breaks it quietly. | A proper column or table, agreed with the schema owners. |
| Roles are not modelled. Everyone is a `member`; the `onboard` group and permission tables are empty. | No owner or admin distinction. | Decide the role model. |
| An invitation must carry a `tenant_uid` or a `tenant_code` (neither is a 422; there is no Unassigned default any more). | A staff member has to know a tenant id or code, and a wrong but valid code puts the person on the wrong customer. | A staff UI that picks the customer. |
| `invited` becomes `active` when sign-up completes in the app (`/auth/signin/okta/complete`, activation attempt), not from an Okta event. | A person who sets a password in Okta outside our screens stays `invited`. | Optional Okta sync job for accounts activated elsewhere; alert on `okta_idx_failed` with `stage=activation_failed`. |
| No UI to invite, resend or cancel. Re-sending is a repeat `POST`. | Not usable by non-technical staff. | Build the staff page after the staff-only endpoint. |

### Reliability and operations

| Gap | Why it matters | Planned fix |
| --- | --- | --- |
| Sign-in state and sessions are kept in memory. | A restart (including `--reload`) or loading the callback twice gives a 400 and the person has to log in again. | A shared store for pending logins and sessions. |
| Token checks had no allowance for clock difference. | A few seconds of drift made sign-in fail. | Fixed here with a 60-second allowance in `auth-core`. |
| Logs have no alerts, no record of which staff member invited whom, and no UI logging. | Problems would go unnoticed. | Alerting, an actor field once the staff endpoint exists. |
| The demo print (`app/demo_print.py`) writes Okta calls to the terminal and `logs/okta-demo-calls.txt`. | Demo-only output, outside the structured logs. | Delete the module and its hook in `app/main.py` after the demo. It is off unless `DEMO_PRINT_OKTA_RESPONSE=true` and `ENVIRONMENT` is local. |
| Local runs read the Okta token from `.env` because Key Vault access was not available. | Bypasses Key Vault. | Not part of this branch: keep Key Vault as the only source. |

## Running the demo

Start everything with `pnpm dev` from the repo root (it applies the migrations, then starts the
web apps, both BFFs, the user-service and the invitation-service). Do not edit code while a login
is in progress: `--reload` restarts a service and loses the in-memory sign-in state. Run
`w32tm /resync` first on a laptop whose clock drifts.
