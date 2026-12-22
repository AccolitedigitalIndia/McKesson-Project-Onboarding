# Deployment environment handoff (for DevOps)

What to set when deploying OnBoard to Azure, and where each value comes from.
The `.env.local` / `.env.dev` files in the apps are for developer laptops only. They are not
used in a deployed environment (the Docker build excludes `**/.env*`), so nothing in them needs
editing for a deployment. Deployed settings come from the places below.

Sources: `apps/*/.env.dev`, `infra/devops/` (chart + values), `infra/docker/web.Dockerfile`.
Verify against those files if anything here looks out of date.

## 1. How configuration reaches each app

| App | Plain settings | Secrets | Build-time |
|---|---|---|---|
| `bff-customer` (API) | `bffCustomer.config` in `infra/devops/values/values-<env>.yaml` (becomes ConfigMap `bff-customer-config`) | Kubernetes Secret named in `bffCustomer.existingSecret` (today `bff-customer-env`), or Azure Key Vault when `keyVault.enabled` | none |
| `web-customer` (SPA) | none at runtime | none (all `VITE_*` values are public) | `--build-arg VITE_*` on `web.Dockerfile`. Vite inlines them into the bundle, so a change needs a rebuild |
| `bff-internal` (staff API) | **Not in the Helm chart yet** | see section 4 | none |
| `web-internal` (staff SPA) | **Not in the Helm chart yet** | none | `--build-arg VITE_*` (same Dockerfile, `APP=web-internal`) |

The chart sets `ENVIRONMENT` itself from `global.environment`. Do not set it by hand.

## 2. `bff-customer` settings

Non-secret, in the values file under `bffCustomer.config`:

| Variable | Value in a deployed environment | Who supplies it |
|---|---|---|
| `LOG_FORMAT` / `SERVICE_NAME` | `json` / `bff-customer` | fixed |
| `TRUSTED_PROXY_COUNT` | `"1"` (one ingress in front today; raise to `"2"` when Front Door ships, `40-edge` in `infra/terraform/README.md`). Too low: every client shares the proxy's address; too high: a caller can pick its logged address. A service behind no ingress logs the calling pod as `client_ip` | DevOps confirms (not yet confirmed) |
| `CORS_ORIGINS` | `https://<web host>` | DevOps (hostname) |
| `WEB_APP_URL` | `https://<web host>`. Used in the invite email link | DevOps |
| `WEB_ORIGIN` | `https://<web host>`. Browser origin for the CSRF check | DevOps |
| `COOKIE_SECURE` | `"true"` | fixed |
| `SIGNIN_GATEWAY` | `okta` | fixed |
| `SIGNIN_TRANSPORT` | `okta_js`. Must match the web build arg `VITE_SIGNIN_TRANSPORT` | dev team |
| `OKTA_ISSUER` | `https://<okta-domain>/oauth2/default` | Okta admin |
| `OKTA_CLIENT_ID` | client id of the customer Okta **Web** app | Okta admin |
| `OKTA_REDIRECT_URI` | `https://<web host>/auth/callback`. Must be registered in Okta | DevOps + Okta admin |
| `OIDC_ISSUER` | same as `OKTA_ISSUER` | Okta admin |
| `OIDC_JWKS_URL` | `<OKTA_ISSUER>/v1/keys` | Okta admin |
| `OIDC_AUDIENCE` | `api://default` (or the authorization server's audience) | Okta admin |
| `STAFF_EMAIL_DOMAINS` + `STAFF_SIGNIN_URL` | Leave **unset** until the staff app is deployed. Then `mckesson.com` and `https://<staff host>/auth/login` | dev team |
| `STAFF_APP_URL` | `https://<staff host>`, only once the staff app is deployed | DevOps |
| `INTERNAL_GROUPS` | Not used for staff sign-in (staff access and roles come from the database). Only decides whether a Bearer-token caller of bff-customer (Swagger, API clients) counts as internal. Default `onboarding:admin` | dev team |
| `ACS_SENDER_ADDRESS` | sender address for invite emails | whoever owns the Azure Communication Services resource |
| `OKTA_ADMIN_ORG_URL` | the Okta org URL (`https://<org>.okta.com`), same as `invitation-service`'s `OKTA_ORG_URL`. Lost-passkey replacement (3.12) | Okta admin |
| `OKTA_ADMIN_CLIENT_ID` | client id of the Okta **API service app** (the one `invitation-service` uses). **DevOps sets the real value at deploy time.** `values-customer-okta-dev.yaml` carries the placeholder `REPLACE-ME`, and the API treats a placeholder as not set: the pod will not start until it is replaced (see the note below the table) | Okta admin, passed on to DevOps |
| `OKTA_ADMIN_KEY_ID` | optional: the key id of that app's key (a JWK's own `kid` is used if unset) | Okta admin |
| `OKTA_ADMIN_DPOP_ENABLED` | optional, default `false`: send the service app's calls with DPoP. Must equal the app's "Require DPoP header" setting in Okta; a mismatch is refused with a clear error | Okta admin |
| `LOST_PASSKEY_REQUIRED_AMR` | optional: the ID-token `amr` values that must be present before the lost-passkey offer (default `pwd email`; confirm against a real Okta token) | Okta admin |
| `PASSKEY_REPLACEMENT_DISABLED` | `"true"` only to run **without** the lost-passkey offer on purpose. Otherwise the API will not start without `OKTA_ADMIN_*` | dev team |
| `WEBAUTHN_RP_ID` | optional, leave unset unless a browser refuses the new passkey: the relying-party ID to add to the options, e.g. `mck.dev-bounteous.com` (the web host or a parent of it) | Okta admin + DevOps |

**Lost-passkey settings (`OKTA_ADMIN_*`): what happens if they are missing.** With
`SIGNIN_TRANSPORT=okta_js` and any `ENVIRONMENT` other than `local`, the API checks these three at
start-up: `OKTA_ADMIN_ORG_URL`, `OKTA_ADMIN_CLIENT_ID` and the secret `OKTA_ADMIN_PRIVATE_KEY`. If
any is empty, or still a placeholder such as `REPLACE-ME`, `CHANGE-ME` or `<client id>`, the pod
refuses to start and the log names the setting. This is on purpose: it stops a deployment from
silently running without the lost-passkey offer. To run without the offer deliberately, set
`PASSKEY_REPLACEMENT_DISABLED: "true"`. The Okta admin must also limit the service app's admin role
to the customer group (`okta-setup.md` 7.2). Run one replica only (sign-in attempts are held in memory).

Secrets (Kubernetes Secret or Key Vault, never git):

| Variable | What it is |
|---|---|
| `DATABASE_URL` | `postgresql://USER:PASSWORD@<server>.postgres.database.azure.com:5432/mckesson?sslmode=require` |
| `OKTA_CLIENT_SECRET` | client secret of the customer Okta Web app |
| `SIGNIN_AUDIT_HMAC_KEY` | long random string. If unset, a random key is used per process |
| `ANTHROPIC_API_KEY` | Claude API key (used by the AI features) |
| `ACS_CONNECTION_STRING` | Azure Communication Services connection string (prod should move to Managed Identity) |
| `OKTA_ADMIN_PRIVATE_KEY` | private key of the Okta API service app (the Key Vault entry `invitation-service` reads, `BFF-EXT-OKTA-PRIVATE-KEY`). **Required** with `SIGNIN_TRANSPORT=okta_js` outside local: the API refuses to start without `OKTA_ADMIN_*` unless `PASSKEY_REPLACEMENT_DISABLED=true`. The service app's admin role must be limited to the customer group (see `okta-setup.md` 7.2) |

Defaults to leave alone unless there is a reason: `SESSION_BACKEND` unset means `db`: sessions live in the
database (`onboard.user_session`). That mode needs `SESSION_REFRESH_TOKEN_KEYS`, `SERVICE_TOKEN_KID` and
`SERVICE_TOKEN_PRIVATE_KEY_PEM`, and the app refuses to start without them. `memory` is refused unless
`ENVIRONMENT=local`. `replicas` must still stay at 1, because sign-in attempts (the steps between the email
and the session) are held in memory.

## 3. `web-customer` build arguments (public values)

```
docker build -f infra/docker/web.Dockerfile --build-arg APP=web-customer \
  --build-arg VITE_API_BASE_URL=/api \
  --build-arg VITE_AUTH_PROVIDER=bff \
  --build-arg VITE_SIGNIN_TRANSPORT=okta_js \
  --build-arg VITE_OKTA_ISSUER=<same as OKTA_ISSUER> \
  --build-arg VITE_OKTA_CLIENT_ID=<same as OKTA_CLIENT_ID> \
  --build-arg VITE_STAFF_APP_URL=https://<staff host>   # only once the staff app exists
  ...
```

- `VITE_API_BASE_URL` defaults to `http://localhost:8000` in the Dockerfile. With the single-host
  ingress, use `/api`.
- `VITE_OKTA_ISSUER` must equal the API's `OKTA_ISSUER`; `VITE_SIGNIN_TRANSPORT` must equal `SIGNIN_TRANSPORT`.
- Optional links (`VITE_CONTACT_MCKESSON_URL`, `VITE_IT_SUPPORT_URL`, `VITE_HELP_CENTRE_URL`, ...) must be
  `https:` or `mailto:`. Unset links render as plain text.

## 4. Staff app (`bff-internal` + `web-internal`), when it is deployed

The staff app is in the Helm chart (`internalIngress`, the `web-internal` template and the `bffInternal`
values). On the Bounteous dev cluster it is deployed as its own release from the overlay
`values-staff-dev.yaml`, layered after `values-customer-okta-dev.yaml`. QA does not deploy it
(`values-customer-okta-qa.yaml`). For another environment it needs:

| Variable | Value | Secret? |
|---|---|---|
| `OKTA_ISSUER` | workforce Okta authorization server | no |
| `OKTA_CLIENT_ID` | client id of the **staff** Okta Web app (dev temporarily reuses the customer app, see the overlay) | no |
| `OKTA_CLIENT_SECRET` | its client secret | **yes** |
| `OKTA_REDIRECT_URI` | `https://<staff host>/auth/callback`. Must be registered in Okta | no |
| `OIDC_ISSUER` / `OIDC_JWKS_URL` / `OIDC_AUDIENCE` | the same server as `OKTA_ISSUER`; session-core checks the Okta access token at sign-in against them | no |
| `WEB_ORIGIN` | `https://<staff host>` | no |
| `COOKIE_SECURE` | `true` (required outside local/dev) | no |
| `LOGIN_FAILURE_URL` | `https://<web host>/login/error?who=staff` | no |
| `DATABASE_URL` | same database | **yes** |
| `SESSION_REFRESH_TOKEN_KEYS`, `SERVICE_TOKEN_PRIVATE_KEY_PEM`, `SERVICE_TOKEN_KID` | bff-internal's **own** session and service-token secrets, not bff-customer's. The app refuses to start without them | **yes** |
| `USER_SERVICE_URL` / `USER_SERVICE_TOKEN` | the admin proxy's calls to user-service; the token is bff-internal's own entry there | token: **yes** |

Staff access and roles are **not** configured in Okta. Staff are pre-provisioned in the database and an
administrator gives them roles in the portal (`okta-setup.md` 5.2). There are no `STAFF_ACCESS_GROUPS` or
`STAFF_ROLE_GROUPS` settings any more.

Do not set `SIGNIN_GATEWAY=mock` (local dev only; refused outside dev).
Outside dev the app refuses to start if Okta endpoint discovery fails and the four `OKTA_*_URL` overrides are not all set.

`web-internal` build args: `VITE_CUSTOMER_APP_URL=https://<web host>` (required, the build fails without it)
and `VITE_SIGNIN_URL=https://<web host>/login`.

## 5. Okta admin console (not in the repo)

For each Okta app (customer Web app, staff Web app):
- Add the sign-in redirect URI: `https://<host>/auth/callback`.
- Add the host as a **Trusted Origin** (both CORS and Redirect).
- Confirm the app is assigned to the right users or groups.

## 6. Things that must all match

The hostname appears in many places, and a mismatch in any one breaks sign-in:
- `ingress.singleHost` (or `ingress.hosts.*`) and the TLS certificate name
- `CORS_ORIGINS`, `WEB_APP_URL`, `WEB_ORIGIN`, `OKTA_REDIRECT_URI`
- the Okta app's redirect URI and Trusted Origin
- the web image's `VITE_*` build args (a hostname change needs a rebuild)

## 7. Current state of the repo's values files

- `values-customer-okta-dev.yaml`: filled in for the Bounteous dev cluster (customer host
  `mck-customer.dev-bounteous.com`, a Let's Encrypt certificate per host). The closest to "deployed" in the repo.
- `values-staff-dev.yaml`: the staff app overlay for that cluster (host `mck.dev-bounteous.com`), layered after the file above.
- `values-internal-dev.yaml`: older internal dev values; check it against `values-customer-okta-dev.yaml` before reusing it.
- `values-dev.yaml`, `values-customer-okta-qa.yaml`, `values-prod.yaml`: skeletons with `REPLACE-ME` markers. The chart refuses
  to render until every one is filled in (hostnames, Key Vault name, tenant ID, workload identity client ID).
  They also omit the Okta, `WEB_ORIGIN` and sign-in settings from section 2, which need adding.
- The dev hostnames and certificates are Bounteous' own; a real client environment needs its own.
