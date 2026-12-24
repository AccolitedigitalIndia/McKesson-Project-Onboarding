# The workflow runner on dev (by hand)

Puts `services/mckesson-onboard-workflow-runner` on the dev cluster as its own Helm release, `onboarding-workflow`, with the workflow
schema (`WFE_*` migrations) and the v2 workflow definitions in the database. Nothing calls the worker yet: the staff
app (`bff-internal`, `/workflow/*`) is the only caller in the code, and it is not part of this. The worker is
reached with `kubectl port-forward`. Values: `values/values-workflow-dev.yaml`. Not built by the pipeline: the
images are built and pushed from a laptop.

Cluster `aks-mckesson-onboarding-dev`, namespace `bounteous-mack-onboard-dev`, resource group
`rg-mckesson-onboarding-account-dev`, registry `acrmckessononboarardingdev`, Key Vault `kv-mckesson-dev01`.

## Who does what

| Step | Needs |
| --- | --- |
| 1. Identity and federated credential | Contributor on the resource group |
| 2. Key Vault read access for it | **An admin**: Owner or User Access Administrator |
| 3. The worker's token in the vault | Key Vault Secrets Officer, and your IP allowed through the vault's firewall |
| 4. Images | AcrPush on `acrmckessononboarardingdev`, Docker |
| 5. to 9. Migrate, load, deploy, check | kubectl access to the namespace, Helm 4, Git Bash for `run-job.sh` |

```powershell
$rg = "rg-mckesson-onboarding-account-dev"; $ns = "bounteous-mack-onboard-dev"; $kv = "kv-mckesson-dev01"
$acr = "acrmckessononboarardingdev.azurecr.io"
az aks get-credentials -g $rg -n aks-mckesson-onboarding-dev
$issuer = az aks show -g $rg -n aks-mckesson-onboarding-dev --query oidcIssuerProfile.issuerUrl -o tsv
```

## 1. Identity

```powershell
az identity create -g $rg -n id-workflow-runner-dev -o none
az identity federated-credential create -g $rg --identity-name id-workflow-runner-dev -n aks-dev `
  --issuer $issuer --subject "system:serviceaccount:${ns}:workflow-runner" --audiences api://AzureADTokenExchange -o none
$clientId = az identity show -g $rg -n id-workflow-runner-dev --query clientId -o tsv
az identity show -g $rg -n id-workflow-runner-dev --query principalId -o tsv   # for the admin, step 2
```

The client ID is not secret. Until it is written into the values file (both `workloadIdentityClientId` fields), the
deploy passes it with `--set` (step 7).

## 2. Key Vault access (admin)

```powershell
$kvId = az keyvault show -n kv-mckesson-dev01 --query id -o tsv
az role assignment create --assignee-object-id <principalId> --assignee-principal-type ServicePrincipal `
  --role "Key Vault Secrets User" --scope $kvId
```

## 3. The worker's token

The worker refuses to start without `WORKFLOW_RUNNER_TOKEN` (24+ characters); callers send it as `X-Service-Token`.
`dev-database-url` is already in the vault.

```powershell
$ip = (Invoke-RestMethod https://api.ipify.org)
az keyvault network-rule add -n $kv --ip-address "$ip/32" -o none
$k = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
az keyvault secret set --vault-name $kv -n dev-workflow-runner-token --value $k -o none; Remove-Variable k
az keyvault network-rule remove -n $kv --ip-address "$ip/32" -o none
```

**The runner's key at the user-service.** The runner makes the customer tenant and its contact through the
user-service (it no longer writes `onboard.*`), so it also needs `USER_SERVICE_URL` (in the values file) and its own
key, `USER_SERVICE_TOKEN` (24+ characters; it refuses to start without them). Create the secret
`dev-workflow-runner-user-service-token`, and add the same value to `dev-user-service-tokens` (the JSON the
user-service reads) as the entry `"workflow-runner"`; deploy the NEW user-service image first and only then restart it so it reads the new
key. **NOTE:** the `workflow-runner` and `configurator-service` entries were added to `dev-user-service-tokens` by hand
and removed again on 2026-12-20, because the user-service image running in dev refuses unknown caller names (a restart
would crash-loop it and take bff-customer and invitation-service with it). Add them back only after the new image is out,
then restart user-service. Create the secret the same way as above (never in a file, never in git).

**Its key at the configurator-service.** The runner reads the workflow definition and its catalogues (the `config`
schema) through the configurator-service, so it also needs `CONFIGURATOR_SERVICE_URL` (in the values file) and its own
key, `CONFIGURATOR_SERVICE_TOKEN` (24+ characters; it refuses to start without them). Create the secret
`dev-workflow-runner-configurator-token` and add the same value to `dev-configurator-service-tokens` (JSON) as the entry
`"workflow-runner"`. The configurator-service (`values-configurator-dev.yaml`, see
`workflow-runner-environments.md`) is deployed together with the worker (the extra releases start in parallel); until it is up the worker answers 503 `config_unavailable`.

## 4. Images

From a clean checkout of the commit you deploy; the tag is its short SHA. Two images: the worker, and `db-migrate`,
which carries the migrations.

```powershell
$tag = git rev-parse --short HEAD
az acr login -n acrmckessononboarardingdev
docker build --platform linux/amd64 -f services/mckesson-onboard-workflow-runner/Dockerfile -t $acr/workflow-runner:$tag .
docker build --platform linux/amd64 -f packages/python/mckesson-onboard-db/Dockerfile -t $acr/db-migrate:$tag packages/python/mckesson-onboard-db
docker push $acr/workflow-runner:$tag; docker push $acr/db-migrate:$tag
```

## 5. Migrations

Check where the database is (`infra/devops/jobs/psql-check.yaml`; read `== migration version`), then migrate. Git Bash:

```bash
infra/devops/scripts/run-job.sh infra/devops/jobs/db-migrate.yaml bounteous-mack-onboard-dev \
  acrmckessononboarardingdev.azurecr.io "$(git rev-parse --short HEAD)"
```

It applies `WFE_0001` to `WFE_0005` after `ROLE_0003` (new schemas `config` and `runtime`; nothing in `onboard`
changes). Run `psql-check` again: the version is `WFE_0005`. `WFE_0001` installs the `btree_gist` extension: if
the job stops on it, the extension must be allowed on the server (`azure.extensions`) first.

**Until the `WFE_*` migrations are on the `dev` branch, a push to `dev` fails its deploy:** the pipeline's
`db-migrate` image is built from `dev`, does not know `WFE_0005`, and Alembic stops ("Can't locate revision").
Merge them to `dev` soon, and hold pushes to `dev` until then.

## 6. Workflow definitions

`infra/devops/jobs/workflow-seed.yaml` loads the v2 onboarding workflow (`onboarding_v2`) and publishes it, in one
transaction, and does nothing if a version is already published. Its header has the commands (a ConfigMap of the
scripts, then the Job). The log ends with `onboarding_v2 | 1 | published` and the five customer types mapped to it.
It adds the internal "Dev approver" user (`dev.approver@example.invalid`, no roles), who approves the workflow.

## 7. Deploy

The dev pipeline now deploys this release on every push to `dev` (`EXTRA_RELEASES` in `environments/dev.conf`), with the
identity IDs already in the values file, so the two `--set ...workloadIdentityClientId` lines below are no longer needed.
By hand, for a first install or a test:

Dry run first, then the release (Helm 4: `--rollback-on-failure` waits, and undoes a failed install):

```powershell
$tag = git rev-parse --short HEAD
$common = @("-n", $ns, "-f", "infra/devops/values/values-workflow-dev.yaml",
  "--set", "global.registry=$acr", "--set", "global.imageTag=$tag",
  "--set", "services.workflow-runner.workloadIdentityClientId=$clientId",
  "--set", "keyVault.workloadIdentityClientId=$clientId")
helm upgrade --install onboarding-workflow infra/devops/charts/onboarding @common --dry-run=server --hide-secret
helm upgrade --install onboarding-workflow infra/devops/charts/onboarding @common --rollback-on-failure --timeout 10m
```

## 8. Check

```powershell
kubectl -n $ns get pods -l app.kubernetes.io/name=workflow-runner
kubectl -n $ns logs deploy/workflow-runner          # worker_started, consumer false, executor false
kubectl -n $ns port-forward svc/workflow-runner 8004:8004
curl.exe localhost:8004/health; curl.exe localhost:8004/ready   # both 200 ({"status":"ready"})
```

## 9. Turn on the background work, one part at a time

Add `-f infra/devops/values/values-workflow-temporal-dev.yaml` (`WORKER_ENGINE: temporal`) to step 7's release
command and look for `worker_started` with `temporal: true`, then `temporal_worker_started`, in the log. The worker needs
a reachable Temporal server (docs/temporal-operations.md). It opens its own database connection to `LISTEN`; if the pod
restarts after this step, look at the form of `dev-database-url` first (that connection takes `sslmode=require`, and
may not take `ssl=require`). The inbox consumer, the executor and the scheduler no longer exist.

With `WORKER_ADAPTERS: "off"` the onboarding's own records are still written (they are not an outside system), and
the lookups (NPI, HIBCC, LexisNexis) wait. `simulated` answers them with made-up data (development only); `manual`
gives a person a task for each.

**Smoke test** (creates real rows in dev's database: an external tenant `OPP_...`, a `pending_approval` user and
the onboarding; use names you can recognise). Save as `start-event.json`, with a new `dedupe_key` and
`opportunity_id` each time:

```json
{
  "event_type": "salesforce.opportunity.secure_voc",
  "dedupe_key": "dev-smoke-0001",
  "occurred_at": "2026-12-11T09:30:00Z",
  "subject": {"opportunity_id": "dev-smoke-0001"},
  "customer_type": "independent_pharmacy",
  "tenant": {"name": "Smoke Test Pharmacy", "salesforce_account_id": "001-dev-smoke-0001"},
  "contact": {"email": "smoke.contact@example.invalid", "first_name": "Smoke", "last_name": "Test"},
  "values": {"primary_contact_email": "smoke.contact@example.invalid"},
  "data": {"source_name": "dev smoke test"}
}
```

```powershell
$token = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String((kubectl -n $ns get secret workflow-runner-env -o jsonpath="{.data.WORKFLOW_RUNNER_TOKEN}")))
curl.exe -s -X POST localhost:8004/events -H "content-type: application/json" -H "X-Service-Token: $token" --data-binary "@start-event.json"
curl.exe -s localhost:8004/tasks -H "X-Service-Token: $token" -H "X-Tenant-Scope: 00000000-0000-0000-0000-000000010000"
Remove-Variable token
```

202 with `"started": true` means the onboarding was created (200 and `duplicate`: that `dedupe_key` was used
before; 409: no published workflow, step 6; 401: wrong token). `X-Tenant-Scope` is the McKesson (super) tenant, which
sees every case; without the header the task list is empty.

## Undo

`helm -n $ns rollback onboarding-workflow` (an earlier revision) or `helm -n $ns uninstall onboarding-workflow`
(removes only the worker; the schema and its data stay). Taking the schema off is `alembic downgrade base`
with the db-migrate image: it drops every schema (`onboard`, `config`, `runtime`, `audit`) and everything in them.

## When it does not start

| Symptom | Cause |
| --- | --- |
| `helm` stops with `services.workflow-runner.workloadIdentityClientId is required` | The `--set` lines are missing (step 7) |
| Pod in `ContainerCreating`, event `FailedMount` ... `403` | Step 2 not done, or not active yet (wait a few minutes) |
| `FailedMount` ... no matching federated identity | The subject is not `system:serviceaccount:<namespace>:workflow-runner` |
| `FailedMount` ... `SecretNotFound` | `dev-workflow-runner-token` is not in the vault (step 3) |
| Log: `WORKFLOW_RUNNER_TOKEN is required` | The token is shorter than 24 characters |
| `/ready` 503, log `readiness_check_failed` | The database cannot be reached |
| Restarts after step 9 | The `LISTEN` connection: see step 9 |
