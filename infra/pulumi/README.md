# Infrastructure

Pulumi TypeScript project that provisions the Azure resources backing the PoC dev environment: resource group, Azure Container Registry, Log Analytics workspace, Container Apps environment + Container App (FastAPI), and Static Web App (Vite SPA).

State backend: Azure Blob (no Pulumi Cloud). Secrets encrypted with `PULUMI_CONFIG_PASSPHRASE`.

## One-time bootstrap (laptop)

Creates the state storage and gives you everything `pulumi login` needs. Run once per developer laptop or CI agent.

```bash
# 1. Log into Azure
az login
az account show --query id -o tsv   # note the subscription ID

# 2. Register the resource providers Pulumi + this runbook touch.
#    Fresh subscriptions leave most namespaces in NotRegistered state, which
#    surfaces as a misleading SubscriptionNotFound error on the first resource
#    create. Registering up front avoids hitting it mid-pulumi-up.
for ns in \
    Microsoft.Storage \
    Microsoft.ContainerRegistry \
    Microsoft.OperationalInsights \
    Microsoft.App \
    Microsoft.Web; do
  az provider register --namespace $ns
done
# Confirm everything is Registered before proceeding (each takes 1-3 min):
for ns in Microsoft.Storage Microsoft.ContainerRegistry Microsoft.OperationalInsights Microsoft.App Microsoft.Web; do
  printf "%-35s %s\n" "$ns" "$(az provider show --namespace $ns --query registrationState -o tsv)"
done

# 3. Create bootstrap resource group + storage account for Pulumi state
#    (separate from rg-lasso-dev so deleting dev infra doesn't nuke state)
az group create --name rg-lasso-tfstate --location eastus

# Storage account names must be globally unique, 3–24 lowercase alphanumeric.
# Pick a suffix that's yours; the commands below assume stlassopulumibnts.
STATE_ACCOUNT=stlassopulumibnts
az storage account create \
  --name $STATE_ACCOUNT \
  --resource-group rg-lasso-tfstate \
  --location eastus \
  --sku Standard_LRS \
  --kind StorageV2 \
  --min-tls-version TLS1_2 \
  --allow-blob-public-access false

# 4. Grant yourself Storage Blob Data Contributor on the account
#    (sub owner doesn't inherit data-plane perms by default)
ME_OID=$(az ad signed-in-user show --query id -o tsv)
SUB_ID=$(az account show --query id -o tsv)
az role assignment create \
  --assignee-object-id $ME_OID \
  --assignee-principal-type User \
  --role "Storage Blob Data Contributor" \
  --scope "/subscriptions/$SUB_ID/resourceGroups/rg-lasso-tfstate/providers/Microsoft.Storage/storageAccounts/$STATE_ACCOUNT"

# 5. Create the state blob container
az storage container create \
  --name state \
  --account-name $STATE_ACCOUNT \
  --auth-mode login
```

## Local shell setup

Add to your shell rc (`~/.zshrc`) or a project `.envrc` (gitignored):

```bash
# Pulumi state backend — Azure Blob (no Pulumi Cloud)
export PULUMI_STATE_STORAGE_ACCOUNT=stlassopulumibnts
export PULUMI_CONFIG_PASSPHRASE='<pick-a-passphrase-save-it-somewhere-safe>'

# Required for the azure-native provider's ARM calls
export ARM_USE_OIDC=false
```

**Critical:** losing the passphrase makes every `secure:` value in `Pulumi.dev.yaml` unrecoverable. Save it in 1Password / your team vault before moving on.

## Pulumi login + stack init

```bash
cd infra/pulumi
# infra/pulumi/ is deliberately outside the pnpm workspace, so tell pnpm
# to treat this directory as a standalone package:
pnpm install --ignore-workspace

pulumi login "azblob://state?storage_account=$PULUMI_STATE_STORAGE_ACCOUNT"

# First run only — creates the dev stack
pulumi stack init dev

# Set the Anthropic key as an encrypted config secret
pulumi config set --secret anthropic_api_key sk-ant-...
```

## First deploy (foundation only — no Container App yet)

Creates RG, ACR, Log Analytics, Container Apps environment, and Static Web App. The Container App is created on a later `pulumi up` once a real image exists in ACR (the stack skips it until `apiImage` config is set).

```bash
pulumi up
```

Sanity-check outputs:

```bash
pulumi stack output acrLoginServer
pulumi stack output swaUrlOut
```

## Build + push the API image, then deploy Container App

```bash
# From repo root
ACR=$(cd infra/pulumi && pulumi stack output acrLoginServer)
SHA=$(git rev-parse --short HEAD)

az acr login --name acrlassodev

docker build \
  --platform linux/amd64 \
  -t $ACR/lasso-api:$SHA \
  -t $ACR/lasso-api:dev-latest \
  -f apps/bff-customer/Dockerfile apps/bff-customer
# --platform linux/amd64 is required when building from Apple Silicon —
# Container Apps rejects arm64 images with "image OS/Arc must be linux/amd64".

docker push $ACR/lasso-api:$SHA
docker push $ACR/lasso-api:dev-latest

# Tell Pulumi to wire the Container App to this image
cd infra/pulumi
pulumi config set apiImage $ACR/lasso-api:$SHA
pulumi up
```

After this `up`, `pulumi stack output apiUrl` returns the Container App's public HTTPS URL.

## Build + deploy the web app

```bash
# From repo root
API_URL=$(cd infra/pulumi && pulumi stack output apiUrl)
SWA_TOKEN=$(cd infra/pulumi && pulumi stack output swaDeployToken --show-secrets)

VITE_API_BASE_URL=$API_URL pnpm --filter @lasso/web-customer build

npx @azure/static-web-apps-cli deploy \
  apps/web-customer/dist \
  --deployment-token $SWA_TOKEN \
  --env production
```

## Smoke test

```bash
curl -fsS $(cd infra/pulumi && pulumi stack output apiUrl)/health
open $(cd infra/pulumi && pulumi stack output swaUrlOut)
```

## Re-deploying after code changes

Repeat the build+push+config-set sequence:

```bash
SHA=$(git rev-parse --short HEAD)
docker build --platform linux/amd64 -t $ACR/lasso-api:$SHA -f apps/bff-customer/Dockerfile apps/bff-customer
docker push $ACR/lasso-api:$SHA
pulumi -C infra/pulumi config set apiImage $ACR/lasso-api:$SHA
pulumi -C infra/pulumi up
```

Pulumi detects the image tag change and creates a new Container App revision. `min-replicas=1, max-replicas=1` means the old revision is replaced; in-memory state is lost across deploys (matches PoC scope).

## Phase 1 — Bitbucket Pipelines CI (`custom:deploy-dev`)

Bitbucket Pipelines runs the same sequence as the laptop runbook above via a manually-triggered `custom:deploy-dev` pipeline. Any branch can be shipped by going to **Bitbucket → Pipelines → Run pipeline → Custom → deploy-dev**.

### One-time: create the CI service principal

```bash
SUB_ID=$(az account show --query id -o tsv)
ACR_ID=$(az acr show --name acrlassodev --query id -o tsv)
STATE_ACCOUNT_ID=$(az storage account show \
  --name $PULUMI_STATE_STORAGE_ACCOUNT --resource-group rg-lasso-tfstate \
  --query id -o tsv)

# Create the SP with Contributor scoped to the dev resource group only.
# Capture the output — the password is only shown once.
az ad sp create-for-rbac \
  --name sp-lasso-dev-ci \
  --role Contributor \
  --scopes "/subscriptions/$SUB_ID/resourceGroups/rg-lasso-dev"
# Note the appId, password, and tenant from the JSON response.

SP_APP_ID=<appId from above>

# Let CI push images to ACR (Container App still pulls via the UAMI / AcrPull).
az role assignment create \
  --assignee $SP_APP_ID \
  --role AcrPush \
  --scope $ACR_ID

# Let CI read/write Pulumi state in the blob container.
az role assignment create \
  --assignee $SP_APP_ID \
  --role "Storage Blob Data Contributor" \
  --scope $STATE_ACCOUNT_ID
```

### One-time: add Bitbucket repository variables

**Repository settings → Pipelines → Repository variables.** Mark every value as **Secured** except `PULUMI_STATE_STORAGE_ACCOUNT`.

| Variable                       | Value                                                                             |
| ------------------------------ | --------------------------------------------------------------------------------- |
| `ARM_CLIENT_ID`                | `appId` from `az ad sp create-for-rbac`                                           |
| `ARM_CLIENT_SECRET`            | `password` from `az ad sp create-for-rbac`                                        |
| `ARM_TENANT_ID`                | `tenant` from `az ad sp create-for-rbac`                                          |
| `ARM_SUBSCRIPTION_ID`          | `az account show --query id -o tsv`                                               |
| `PULUMI_STATE_STORAGE_ACCOUNT` | `stlassopulumibnts` (non-secret — just the bootstrap account)                     |
| `PULUMI_CONFIG_PASSPHRASE`     | the passphrase you saved during bootstrap                                         |
| `SWA_DEPLOYMENT_TOKEN`         | `pulumi -C infra/pulumi stack output swaDeployToken --show-secrets` — set it once |

The SP credentials use the `ARM_*` names (not `AZURE_*`) because Pulumi's azure-native provider and Azure Blob state backend read those directly — no runtime aliasing. `az login --service-principal` receives `--password "$ARM_CLIENT_SECRET"` as an explicit CLI arg (it does not auto-source `AZURE_CLIENT_SECRET` from the environment — that's an Azure SDK behavior, not an az CLI one). `/proc` exposure of the CLI arg is bounded because the Bitbucket step runs in an isolated per-pipeline container and Bitbucket's value-masking covers it in logs.

The SWA deploy token is read from stack output once after Phase 0 bootstrap and pasted into the Bitbucket Secured variable. CI never calls `pulumi stack output --show-secrets` (which bypasses Bitbucket's log masking) — the value flows through the repo variable instead, which Bitbucket masks in build logs automatically. Rotate the Bitbucket variable manually if the SWA resource is ever destroyed and recreated (the token changes then and only then).

### Running a deploy

From Bitbucket, open the branch you want to ship and pick **Pipelines → Run pipeline → Custom → `deploy-dev`**. The step installs tooling, authenticates as the SP, builds/pushes the API image tagged with the short commit SHA, runs `pulumi up`, builds the web bundle with `VITE_API_BASE_URL` baked in, and deploys to SWA.

## Operational controls

### Rate limiting (app-level)

The FastAPI app uses `slowapi` to cap per-client request rates. The dev deployment has:

- **Default: 100 req/min per client IP** across every route, enforced by `SlowAPIMiddleware`.
- **`/auth/mock-token`: 20 req/min** (tighter — the endpoint mints mock JWTs, so a runaway loop shouldn't be able to flood it).
- **`/health`: exempt** — Container Apps liveness + readiness probes hit it several times a minute and should never be throttled.

Storage is in-memory on the Container App replica. The pinned `min=max=1` replica count keeps that coherent; if we ever scale out, `limiter` needs a Redis backend.

**Client IP keying comes from our code, not uvicorn.** `apps/bff-customer/src/app/limiter.py` defines a small `key_func` that reads the **rightmost** `X-Forwarded-For` entry directly from `request.headers`. Envoy appends the real TCP peer IP to the header on ingress without stripping client-supplied values, so the rightmost entry is what Envoy wrote and can't be spoofed; the leftmost entries are whatever the client sent. A naive leftmost key would let an attacker rotate a fake leftmost IP every request and never hit the limit. `--forwarded-allow-ips=*` is still passed to uvicorn, but its only job here is ensuring `request.url.scheme` reflects `https` for URL-generation code; the rate limiter no longer depends on it.

**Counters reset on revision replacement.** Container Apps replaces the running replica whenever a new revision deploys, which wipes the in-memory bucket state. So in the middle of an attack, redeploying gives the attacker a fresh budget. That's fine for the PoC threat model — redeploys happen for code changes, not as a response to abuse — but it's why the Anthropic spend cap below exists as a backstop.

To tighten a specific endpoint (e.g. once `/l1/*` LLM routes land), add `@limiter.limit("10/minute")` on the handler and take the `request: Request` parameter. Relaxing the global default is a config change in `apps/bff-customer/src/app/limiter.py`.

### Authentication (Supabase Auth)

Real user authentication is provided by **Supabase Auth** on the free tier, email OTP code flow. The decision record and vendor comparison is [ADR-0004](../knowledge/architecture-decisions/0004-supabase-auth-poc.md). The code scaffold is already landed; activation is two Pulumi config sets plus a redeploy.

#### One-time project setup (laptop)

1. Sign up at <https://supabase.com/dashboard/> with a Bounteous email. Free plan, no credit card.
2. Create a new project. Capture the **Project ref** (the subdomain of `supabase.co`, e.g. `abcxyzmnopqrstuv`) and the **Publishable key** (`sb_publishable_...`) from **Settings → API Keys**. If the project still shows a legacy anon key, prefer the publishable key — they are functionally equivalent, but publishable is the current recommended format.
3. **Authentication → URL Configuration** — add:
   - Site URL: `https://<swa-hostname>` where `<swa-hostname>` is the value of `pulumi -C infra/pulumi stack output swaDefaultHostname`.
   - Additional redirect URLs: `http://localhost:5173` for local dev.
4. **Authentication → Providers → Email** — confirm "Email" is enabled; disable "Confirm email" for the PoC.
5. **Authentication → Sign In / Providers** — disable **"Allow new users to sign up"** so only dashboard-provisioned users can authenticate.
6. **Authentication → Email Templates → Magic Link** — edit the template body to send only the OTP code (`{{ .Token }}`), not a link. Corporate email scanners prefetch URLs in incoming email and consume the OTP before the user can click, so the app signs users in via code entry instead of URL navigation. The OTP length is configurable per project (4-10 digits) under **Authentication → Providers → Email**. Example body:

   ```html
   <h2>Your sign-in code</h2>
   <p>Enter this code to sign in:</p>
   <p><strong style="font-size: 1.5rem; letter-spacing: 0.2em;">{{ .Token }}</strong></p>
   <p>This code expires in 1 hour.</p>
   ```

7. **Settings → JWT Keys** — confirm the current JWT signing key is `ECC (P-256)` or `RSA` (new projects default to asymmetric). If it's still `Legacy HS256`, click **"Create Standby Key"** and then use the standby's actions menu to rotate it to current. Our backend verifies against the JWKS endpoint, which requires an asymmetric key.
8. Invite stakeholders: **Authentication → Users → Add user → Create new user** with their email. No password needed — they'll request a code from the login page whenever they sign in.

#### Activating Supabase on the dev stack

From a laptop with `PULUMI_CONFIG_PASSPHRASE` set:

```bash
pulumi -C infra/pulumi config set supabaseProjectRef abcxyzmnopqrstuv
pulumi -C infra/pulumi config set supabasePublishableKey 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...'
pulumi -C infra/pulumi up
```

Then trigger a `custom:deploy-dev` pipeline so the SWA bundle rebuilds with `VITE_AUTH_PROVIDER=supabase` + `VITE_SUPABASE_URL` + `VITE_SUPABASE_PUBLISHABLE_KEY` baked in, and the Container App picks up the new `OIDC_*` env vars. `MOCK_AUTH` flips to `false` automatically because `supabaseProjectRef` is set.

Smoke test:

```bash
curl -fsS "$(pulumi -C infra/pulumi stack output apiUrl)/health"  # still public, still 200
# Browser: visit the SWA URL, enter an invited user's email, click Sign in,
# enter the OTP code from the email. Confirm the onboarding page loads.
open "$(pulumi -C infra/pulumi stack output swaUrlOut)"
```

Once the smoke test passes, re-enable auto-deploy on develop by uncommenting the `- step: *deploy-dev-azure` line in `bitbucket-pipelines.yml` under `branches: develop:`.

#### Keep-alive (avoid 7-day auto-pause)

Supabase Free pauses projects after 7 days of inactivity. For a demo environment that sits idle between stakeholder sessions, a daily PostgREST query resets the inactivity timer.

The pipeline step is defined under `pipelines.custom.supabase-keepalive` in `bitbucket-pipelines.yml` and hits `GET /rest/v1/keepalive?select=id&limit=1`. `/auth/v1/health` is a GoTrue process check with no Postgres round-trip and does not reset the pause timer. Bitbucket Pipelines schedules are not defined in YAML — they're configured in the Bitbucket UI and point at a custom pipeline.

Setup (one-time):

1. **Supabase SQL Editor** — create the keepalive table and grant anon access:

   ```sql
   CREATE TABLE IF NOT EXISTS public.keepalive (id int PRIMARY KEY DEFAULT 1);
   INSERT INTO public.keepalive VALUES (1) ON CONFLICT DO NOTHING;
   ALTER TABLE public.keepalive ENABLE ROW LEVEL SECURITY;
   CREATE POLICY "anon_select" ON public.keepalive FOR SELECT TO anon USING (true);
   GRANT SELECT ON public.keepalive TO anon;
   ```

2. **Bitbucket → Repository settings → Pipelines → Repository variables**, add two variables (both non-secret — the publishable key is meant to be embedded in the SPA bundle):
   - `SUPABASE_URL` — value from `pulumi -C infra/pulumi stack output supabaseUrlOut`.
   - `SUPABASE_PUBLISHABLE_KEY` — value from `pulumi -C infra/pulumi stack output supabasePublishableKeyOut`.

3. **Repository sidebar → Pipelines → ⋯ (more menu, top-right) → Schedules → New schedule**:
   - Branch: `develop`
   - Pipeline: `custom: supabase-keepalive`
   - Cron: Daily

4. Verify by running `custom:supabase-keepalive` manually once from the Pipelines page; expect a green run with `Supabase keep-alive ping OK` in the log.

Cadence can be changed in the schedule UI without a code change. The 7-day pause window means daily has 7× headroom; every-few-days is also fine.

#### Enabling self-register temporarily

Two gates must both be open for new users to sign themselves up from the login page:

1. **Supabase project setting** — **Authentication → Sign In / Providers → Allow new users to sign up**. Disabled by default per setup step 5.
2. **Pulumi `allowSignup` config** — drives `VITE_ALLOW_SIGNUP` in the SWA bundle, which controls `shouldCreateUser` on `signInWithOtp`. Defaults to false.

To enable for a demo (and roll back immediately afterward):

```bash
# Flip on
pulumi -C infra/pulumi config set allowSignup true
pulumi -C infra/pulumi up
# Also flip the Supabase dashboard setting, then trigger custom:deploy-dev
# so the SWA bundle rebuilds with VITE_ALLOW_SIGNUP=true.

# Flip off
pulumi -C infra/pulumi config set allowSignup false
pulumi -C infra/pulumi up
# Flip the Supabase dashboard setting back.
```

Either gate being false blocks self-register, so the client-side flag is defense-in-depth against an accidental flip of the server-side one.

#### Setting roles on users

`get_auth_context()` reads roles (`groups`) and tenant (`org_id`) from the JWT's `app_metadata` claim, with a top-level fallback. Supabase puts admin-set custom claims in `app_metadata` (admin-only, not user-editable). Until `app_metadata` is set on a user, `ctx.groups` is empty — that's a safe default but means group-gated routes won't accept the user. Set `app_metadata` via **SQL Editor** (left sidebar):

```sql
UPDATE auth.users
SET raw_app_meta_data = raw_app_meta_data || '{"groups":["onboarding:admin"],"org_id":"org-mck-east"}'::jsonb
WHERE id = '<user-uid-from-dashboard>';
```

`||` merges rather than replaces so other fields (provider, etc.) aren't clobbered. Changes take effect on the next token issuance; users may need to sign out and back in.

#### Admin access (avoid single-admin bottleneck)

Invite 1-2 Bounteous teammates as Supabase organization admins so no single person holds the keys to the project. **Organization settings → Team → Invite**, role **Administrator**. Administrators can manage Auth → Users (invite stakeholders, reset, revoke) without needing to own the organization or see billing. Check the free-tier seat limit before inviting many people.

#### Rolling back to mock auth

```bash
pulumi -C infra/pulumi config rm supabaseProjectRef
pulumi -C infra/pulumi config rm supabasePublishableKey
pulumi -C infra/pulumi up
# Redeploy via pipeline to rebuild the SWA bundle in mock mode.
```

#### If we pivot to WorkOS or Auth0

See the "If we pivot" section of ADR-0004. The vendor-neutral commits (PyJWT migration, provider abstraction, JWKS verification path, optional audience) do not need to change; the swap adds one `apps/web-customer/src/lib/auth/<vendor>.tsx`, a small claim mapper if namespaces exist, and new Pulumi config keys for the new tenant.

### Known follow-ups before AI routes land

- **Public ingress + mock auth.** Addressed in code by Supabase Auth (see "Authentication" above) but not yet activated on the stack. Until `supabaseProjectRef` + `supabasePublishableKey` are set in Pulumi config and the stack has been deployed with Supabase active, the mock-auth-on-public-ingress gap still exists and auto-deploy on `develop` stays commented out.
- **In-memory rate limiter + revision replacement.** Counter state lives per-replica and wipes on every deploy. An attacker who triggers a redeploy (not possible via the app today, but via social-engineering the pipeline, yes) resets their own bucket. Move to a Redis-backed limiter if this matters.
- **Supabase organization ownership.** The project is currently owned by an individual Bounteous email. For long-lived deployments this should transfer to a shared service account (distribution list) so no one person's departure blocks admin access. Acceptable for PoC scope; revisit if the project extends beyond the initial window.

### Anthropic spend cap

The rate limit is the code-side guard. The account-side guard is an explicit spending cap in the Anthropic console — belt-and-braces so a bug, leaked SWA URL, or fast-looping agent can't run up an open-ended bill.

One-time, from the account owner:

1. Log into <https://console.anthropic.com/> as the account owner (Bounteous billing).
2. **Settings → Billing → Spend limits**. Set a monthly cap appropriate to the PoC — start conservative (e.g. **$50/month**).
3. **Settings → Billing → Alerts**. Enable email alerts at **50%** and **80%** of the cap so we hear about runaway usage before the cap actually trips.
4. Review the cap before any demo that expects heavier LLM use; raise if needed, then lower again afterwards.

When the cap is reached, Anthropic API calls start returning `429 overloaded` / spend-limit errors. `slowapi` won't catch those (the calls go out-of-process), so the FastAPI handler needs to treat Anthropic errors as a 5xx and surface a user-visible fallback. That's a separate hardening item tracked under Q1 (demo env hardening).
