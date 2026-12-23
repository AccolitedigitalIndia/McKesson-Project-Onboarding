# Wiring the case service and the runner's service keys (dev, QA)

The workflow runner calls two internal services to start an onboarding: **user-service** (the customer tenant and
the primary contact) and **case-service** (the case and its records). Since MPL-1061 the runner refuses to start
without `CASE_SERVICE_URL`, `CASE_SERVICE_TOKEN`, `USER_SERVICE_URL` and `USER_SERVICE_TOKEN`. A deploy of the new
runner image before the steps below makes the runner pod fail on a missing secret, and every workflow stops, not only
the Salesforce start event. **Do the steps in this order, and merge the PR that deploys the new runner only after step 3.**

Names are for dev; in QA use `qa-` and `kv-mckesson-onboard-qa`. Values are made up here and never stored in the repo.

## 1. The identity (Terraform)

`case-service` has an entry in `infra/terraform/envs/<env>/workloads.tfvars`.

**Dev has no Terraform state yet** (`envs/dev/workloads.tfvars`: "Dev import, then dev cluster rebuild" is not run), so
a plan there would try to create every identity, not only this one. In dev, do by hand what the module would do:
create `id-case-service-dev`, its federated credential (named `aks-dev`, like the configurator's) and its
"Key Vault Secrets User" role on `kv-mckesson-dev01`, then mirror all three in the tfvars so the later import finds
them. Where Terraform state exists (QA), apply the layer and read the client ID:

```powershell
bash infra/terraform/scripts/run-layer.sh dev 30-cluster plan     # only id-case-service-dev, its federated credential and its vault role should be new
bash infra/terraform/scripts/run-layer.sh dev 30-cluster apply
```

The client ID (output `workload_identity_client_ids`) goes into `services.case-service.workloadIdentityClientId` in
`values-customer-okta-<env>.yaml` (step 4).

## 2. The keys (Key Vault)

**Automated:** the case-service secrets below (`<env>-workflow-runner-case-service-token`, `<env>-case-service-tokens`) are written by the
deploy step "Case-service secrets" (`infra/devops/jobs/case-service-secrets.yaml`) when `SECRETS_WRITER_CLIENT_ID` is set in
`environments/<env>.conf`; the commands here are the manual fallback (and the way to add the runner entry to the user-service JSON).

One key per caller, 24+ characters. The runner's key is the value of the `workflow-runner` entry in each service's
token JSON, and also its own secret, which the runner mounts. JSON goes through a file because `az` on Windows
mangles quotes in `--value`.

```powershell
$kv = 'kv-mckesson-dev01'
function New-Key { [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)) }
$userKey = New-Key; $caseKey = New-Key
az keyvault secret set --vault-name $kv -n dev-workflow-runner-user-service-token --value $userKey -o none
az keyvault secret set --vault-name $kv -n dev-workflow-runner-case-service-token --value $caseKey -o none
# case-service: a new secret
$f = New-TemporaryFile
[IO.File]::WriteAllText($f, (@{ 'workflow-runner' = $caseKey } | ConvertTo-Json -Compress))
az keyvault secret set --vault-name $kv -n dev-case-service-tokens --file $f -o none; Remove-Item $f
Remove-Variable caseKey
```

user-service already has `dev-user-service-tokens` (`bff-customer`, `invitation-service`). The runner's entry in it
must be added **only after the new user-service image is deployed**: the image running in dev today refuses unknown
caller names, so a restart with the new entry would crash-loop it and take bff-customer and invitation-service with it
(`workflow-runner-dev.md` records the 2026-12-20 removal). Dev already needed `USER_SERVICE_URL`/`USER_SERVICE_TOKEN`;
only `CASE_SERVICE_*` is new, so until the new user-service image is out create **only the case-service key and
`dev-case-service-tokens`** above. Then add the entry, keeping the two that exist, and restart user-service (it reads
the JSON at start):

```powershell
$cur = az keyvault secret show --vault-name $kv -n dev-user-service-tokens --query value -o tsv | ConvertFrom-Json
$cur | Add-Member -NotePropertyName 'workflow-runner' -NotePropertyValue $userKey -Force
$f = New-TemporaryFile
[IO.File]::WriteAllText($f, ($cur | ConvertTo-Json -Compress))
az keyvault secret set --vault-name $kv -n dev-user-service-tokens --file $f -o none; Remove-Item $f
Remove-Variable userKey, cur
kubectl -n bounteous-mack-onboard-dev rollout restart deployment/user-service
```

| Secret | Used by | Content |
| --- | --- | --- |
| `dev-workflow-runner-user-service-token` | workflow-runner (`USER_SERVICE_TOKEN`) | the `workflow-runner` key of `dev-user-service-tokens` |
| `dev-workflow-runner-case-service-token` | workflow-runner (`CASE_SERVICE_TOKEN`) | the `workflow-runner` key of `dev-case-service-tokens` |
| `dev-case-service-tokens` | case-service (`CASE_SERVICE_TOKENS`) | JSON `{"workflow-runner": "<key>", "bff-internal": "<key>"}` (the second entry: see "The staff API's key") |
| `dev-database-url` | case-service (`DATABASE_URL`) | the shared database URL (already there) |

Rotation today needs both sides restarted together (one key per caller); a two-key overlap is not built.

## 3. Check before merging

```powershell
az keyvault secret list --vault-name $kv --query "[?starts_with(name,'dev-workflow-runner-') || name=='dev-case-service-tokens'].name" -o tsv
```

All four names must be listed: `dev-workflow-runner-tokens`, `dev-workflow-runner-user-service-token`,
`dev-workflow-runner-case-service-token` and `dev-case-service-tokens`.

## 4. Switch case-service on (values) and deploy

In `values-customer-okta-<env>.yaml`: paste the client ID, set `services.case-service.enabled: true`. The chart
refuses the all-zero placeholder once enabled, so a missing ID fails the render, not the cluster. The runner's
`CASE_SERVICE_URL` and `USER_SERVICE_URL` are already in `values-workflow-dev.yaml`. The staff release
(`onboarding-staff`) switches case-service off (`values-customer-parts-off.yaml`) so only the customer release owns it.

After the deploy, `kubectl -n bounteous-mack-onboard-dev get pods` shows `case-service` Ready (`/ready` checks the
database) and the runner Running. A runner pod stuck in `ContainerCreating` with `SecretNotFound` means step 2 is incomplete.

## The staff API's key (onboarding settings, MPL-1081 / MPL-1082)

The onboarding settings API lives in case-service, and the staff API (`bff-internal`) calls it for the settings screen
(`/api/onboarding-settings`, `configurator.access`). That is a second caller, with its own key. `bff-internal` calls
case-service only when `CASE_SERVICE_URL` and `CASE_SERVICE_TOKEN` are set (unset: 503 on those routes only, the rest of
the staff API is unaffected). `values-staff-<env>.yaml` mounts `<env>-staff-case-service-token` unconditionally: until
that secret exists the bff-internal pod stays in `ContainerCreating` and the **whole** staff API is down, not only the
settings routes.

**The deploy makes the key.** The "Case-service secrets" step (`jobs/case-service-secrets.yaml`) runs before the Helm
releases and, for dev and qa, creates `<env>-staff-case-service-token` if it is missing and adds the matching
`bff-internal` entry to `<env>-case-service-tokens` (keeping the `workflow-runner` entry). It never overwrites a key,
prints none, and stops if the secret and the JSON entry disagree. Because case-service reads the JSON at start, restart
it once after the first run that added the entry:

```powershell
kubectl -n bounteous-mack-onboard-dev rollout restart deployment/case-service
```

Order of a release that brings the settings API: merge and deploy the case-service image (it knows `bff-internal`; an
older image refuses that name at start-up) together with, or before, the staff API. The Job runs first inside the same
deploy, so the secret is there when the staff pod starts. Without the Job (no `SECRETS_WRITER_CLIENT_ID`), create the
secret by hand before the staff release:

```powershell
$kv = 'kv-mckesson-dev01'   # qa: kv-mckesson-onboard-qa, and qa- in the names
function New-Key { [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)) }
$staffKey = New-Key
az keyvault secret set --vault-name $kv -n dev-staff-case-service-token --value $staffKey -o none
$cur = az keyvault secret show --vault-name $kv -n dev-case-service-tokens --query value -o tsv | ConvertFrom-Json
$cur | Add-Member -NotePropertyName 'bff-internal' -NotePropertyValue $staffKey -Force   # keeps the workflow-runner entry
$f = New-TemporaryFile
[IO.File]::WriteAllText($f, ($cur | ConvertTo-Json -Compress))
az keyvault secret set --vault-name $kv -n dev-case-service-tokens --file $f -o none; Remove-Item $f
Remove-Variable staffKey, cur
```

| Secret | Used by | Content |
| --- | --- | --- |
| `dev-staff-case-service-token` | bff-internal (`CASE_SERVICE_TOKEN`; `CASE_SERVICE_URL` is in `values-staff-dev.yaml`) | the `bff-internal` key of `dev-case-service-tokens` |

`ONBOARDING_MAX_LOOKUP_BUDGET_SECONDS` (case-service, default 135) is the longest a lookup source may be set to take
(tries x timeout + waits). Keep it 15 seconds below the runner's `EXECUTOR_SEND_TIMEOUT_SECONDS` (default 150). The
freeze date is the database parameter `onboarding_settings_freeze_from` (seeded 2027-02-03 by the migration), not a value here.

## QA

QA has the runner release (`environments/qa.conf`, `values-workflow-qa.yaml`), so the same steps apply with `qa-` names and
`kv-mckesson-onboard-qa`. The identity `id-case-service-qa` exists and its client ID is in `values-customer-okta-qa.yaml`. The
two vault secrets (`qa-workflow-runner-case-service-token`, `qa-case-service-tokens`) are written by the deploy step
"Case-service secrets" (`infra/devops/jobs/case-service-secrets.yaml`, from inside the cluster) once `SECRETS_WRITER_CLIENT_ID`
is set in `environments/qa.conf`. Make sure `qa-user-service-tokens` has the `workflow-runner` entry: without these the QA runner
pod does not start.

## Not done here

- A NetworkPolicy so only the runner reaches case-service and the new user-service routes.
- A two-key overlap for rotation.
