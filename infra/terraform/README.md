# infra/terraform

Terraform for the project's Azure infrastructure, for the **dev** and **QA** environments (UAT and prod are
added later by copying an `envs/` folder). The code is the same for every environment; only the files in
`envs/<env>/` differ.

Terraform owns the **Azure** layer. Everything inside the Kubernetes cluster (namespaces, Deployments,
Ingress, SecretProviderClass) stays with the Helm chart in [infra/devops](../devops/README.md). Terraform
outputs (Key Vault name, tenant ID, per-app identity client IDs, registry, ingress IP) feed the Helm values.

Diagrams (draw.io: OnBoard infrastructure, microservice inventory, running in dev today, network architecture to the
EARB slide 15 checklist), drawn only from the EARB
Planning deck and this repo: [docs/architecture.drawio](docs/architecture.drawio). Open it with the VS Code "Draw.io Integration" extension or at
[app.diagrams.net](https://app.diagrams.net).

## Status

**QA is deployed first, in South India** (Central India would not create its PostgreSQL size). Dev keeps
running as it is in Central India, unmanaged; its import code is ready for later.

| Part                                              | State                                                           |
| ------------------------------------------------- | --------------------------------------------------------------- |
| Layout, modules, layers 10/20/30, dev + QA settings | written; CI runs `fmt`, `validate`, tests and `tflint`           |
| QA state storage (`00-bootstrap`, a few `az` commands) | done: `stmckonboardtfstate` in QA's resource group, container `tfstate-qa` |
| QA build (10-foundation, 20-data, 30-cluster)     | **applied** from a laptop (2026-12-02); the plans are clean       |
| Dev import, then dev cluster rebuild              | later; not run yet                                              |

Provider: `azurerm` **5.x** (`~> 5.15`). 5.0 renamed several attributes; check the 5.x docs, not 4.x examples.

Nothing is open for QA's Terraform: the QA group's object ID is already in `envs/qa/cluster.tfvars`
(`cluster_access`) and `envs/qa/foundation.tfvars` (`key_vault_secrets_officer_group_ids`). Whoever runs it
needs Owner on `rg-mckesson-onboarding-account-qa`.

## Layout

```
infra/terraform/
├── .terraform-version   Terraform version used by CI (keep your laptop on the same 1.17.x)
├── .tflint.hcl          lint rules
├── modules/             reusable building blocks, one per Azure service. Never run directly.
├── layers/              what you run: one state file per layer per environment
│   ├── 00-bootstrap/    state storage: a README of az commands, run by hand once
│   ├── 10-foundation/   network, monitoring, Key Vault, container registry, ingress IP
│   ├── 20-data/         PostgreSQL, storage, ACS email (protected from deletion)
│   └── 30-cluster/      AKS + one workload identity per app + the GitHub Actions deploy identity
├── envs/
│   ├── dev/             backend.hcl + common/foundation/data/cluster/workloads .tfvars
│   └── qa/
└── scripts/run-layer.sh plan one layer for one environment, or apply the plan it saved
```

**Order.** The numbers are the apply order: each layer needs the ones before it. Destroy goes the other way.
The gaps leave room (`15-...`) without renaming, and a layer cannot be renamed lightly because its name is
its state file name.

**Which settings each layer reads** (a later file wins):

| Layer           | Reads from `envs/<env>/`                                |
| --------------- | ------------------------------------------------------- |
| `10-foundation` | `common.tfvars`, `foundation.tfvars`                    |
| `20-data`       | `common.tfvars`, `data.tfvars`                          |
| `30-cluster`    | `common.tfvars`, `cluster.tfvars`, `workloads.tfvars`   |

`common.tfvars` holds what every layer needs: environment name, region, tags, name overrides.

**State.** One storage account (`envs/<env>/backend.hcl`), one container per environment, one file per layer
(`10-foundation.tfstate`, ...). Entra ID access only, no storage keys. For now the account sits in QA's
resource group; it moves to `rg-mckesson-onboarding-tfstate` later (`layers/00-bootstrap/README.md`).

## Rules

- **No secret values in the Terraform code or its settings files.** Terraform creates Key Vaults and grants
  access; people or the pipeline write the secrets. Passwords Terraform must pass on (the PostgreSQL admin) go
  through write-only attributes, which are never stored.
- **State can still hold secrets.** Some resources expose secrets as attributes, and Terraform keeps those in
  state even though no code reads them: Azure Communication Services (its keys and connection strings) and,
  possibly, the storage account (its access keys, even with shared keys off). Treat read access to the state as
  secret-level access: it is one account for both environments, so give people a `Storage Blob Data` role on
  their environment's container, not on the whole account (`layers/00-bootstrap/README.md`).
- **Resource groups are not managed here.** They are created by hand; Terraform only looks them up, so no plan
  can delete one.
- **No portal changes to managed resources.** Change the code and open a pull request. The Key Vault IP allowlist
  is in `foundation.tfvars` for that reason. A change made in the portal is undone by the next apply.
- Everything holding data has `prevent_destroy`.

## Running it from a laptop

Every apply runs from a laptop (GitHub has no apply workflow). Needs Terraform 1.17.x and the Azure CLI, signed
in with an account that has Owner on the environment's RG (`30-cluster` and the Key Vault grants create role
assignments; Contributor is enough for the rest).

Git Bash, from the repo root (picks the right files for you):

```bash
az login
export ARM_SUBSCRIPTION_ID=$(az account show --query id -o tsv)
export TF_VAR_postgresql_administrator_password='<password>'   # 20-data only; never in a file

bash infra/terraform/scripts/run-layer.sh qa 10-foundation plan    # saves qa.tfplan + plan.txt: read plan.txt
bash infra/terraform/scripts/run-layer.sh qa 10-foundation apply   # applies that saved plan; it does not plan again
bash infra/terraform/scripts/run-layer.sh qa 20-data plan
bash infra/terraform/scripts/run-layer.sh qa 30-cluster plan
```

`apply` applies exactly the plan you read: it refuses to run without a saved plan for that environment and
layer, and Terraform refuses a plan the state has changed under since (plan again).

`20-data` needs `TF_VAR_postgresql_administrator_password` on **every** plan and apply where
`administrator_password_version` is set (QA): the provider requires the password and its version together.
Terraform sends the password to Azure only when the version number changes, so an unchanged version leaves the
server's password alone. A new server without a version fails the plan with a clear message.

Or PowerShell, from `infra/terraform`:

```powershell
az login
$env:ARM_SUBSCRIPTION_ID = az account show --query id -o tsv

terraform -chdir=layers/10-foundation init -reconfigure `
  -backend-config="../../envs/qa/backend.hcl" -backend-config="key=10-foundation.tfstate"
terraform -chdir=layers/10-foundation plan `
  -var-file="../../envs/qa/common.tfvars" -var-file="../../envs/qa/foundation.tfvars"
```

Switching environment needs `init -reconfigure` (the script always does it). After `20-data`, put the
PostgreSQL password in QA's Key Vault for the apps.

## The dev import (later)

Dev's resources already exist, so `10-foundation` and `20-data` adopt them through their `imports.tf`
(`import_existing = true` in `envs/dev/common.tfvars`) instead of creating them. The values in
`envs/dev/*.tfvars` were read from Azure on 2026-11-30.

**Dev import: extra tasks for `id-configurator-service-dev`** (created by hand on 2026-12-20): import the identity, its
federated credential and its `Key Vault Secrets User` role assignment. The hand-made credential is named `aks-dev`; the
module names it `<namespace>-<service_account>` (`bounteous-mack-onboard-dev-configurator-service`), so the first plan
shows a replace of the credential: expected, harmless (same issuer and subject), apply it once the import is done. The
other hand-made dev identities (for example `id-workflow-runner-dev`) have the same `aks-dev` naming.

**Dev import: `id-case-service-dev` and `id-case-service-qa`** (both exist in Azure, made by hand on 2026-12-22: the dev one with the
credential `aks-dev`, the QA one with `bounteous-mack-onboard-qa-case-service`, each with `Key Vault Secrets User` on the vault):
import the identity, its federated credential and the role assignment with `module.workload_identity["case-service"]`, as above.
Dev's credential is the hand-made `aks-dev`, so its first plan shows the usual replace; QA's has the module's own name, so none.
QA's state exists, so its first `30-cluster` plan shows the three as imports to do.

**`secrets-writer`** (workloads entry in dev and QA, `key_vault = "secrets_officer"`): the only identity that may write Key Vault
secrets. The deploy workflow's step "Case-service secrets" runs `infra/devops/jobs/case-service-secrets.yaml` as its service
account to write the case service's two keys from inside the cluster (the vault firewalls admit the cluster, not a GitHub
runner). After the apply, put `terraform output workload_identity_client_ids` -> `secrets-writer` into `SECRETS_WRITER_CLIENT_ID`
in `infra/devops/environments/<env>.conf`; while it is empty the step is skipped with a notice.

`id-secrets-writer-qa` was applied (targeted, 3 resources) on 2026-12-22. `id-secrets-writer-dev` was made by hand the same day (identity, credential
`bounteous-mack-onboard-dev-secrets-writer`, `Key Vault Secrets Officer` on `kv-mckesson-dev01`) because dev has no state: import it with the rest.
QA state, 2026-12-22: `case-service` and `configurator-service` (identity, credential, Key Vault role) and the `github_deploy` credential
`refs/heads/qa-release` existed in Azure and were imported into `tfstate-qa` (`terraform import`, state only). The next plan then wanted
to replace `id-case-service-qa` (made with `az`, which defaulted to `centralindia`; the layer uses `southindia`, and a location cannot
change) and to create the `workflow-runner` storage role on `3-party-api-logs` (it did not exist). Make hand-made identities with
the environment's region (QA `southindia`, dev `centralindia`: `az` defaults to `centralindia`, which is right for dev only).

Import commands for `id-configurator-service-dev`, run in `layers/30-cluster` after `init` with dev's backend (not run yet;
Terraform is not installed on the author's machine; replace `<sub>` with the subscription id and `<guid>` with the id of the
existing role assignment, read from `az role assignment list --assignee <principalId> --scope <vault id>`):

```bash
RG=rg-mckesson-onboarding-account-dev   # the identity's resource group
VAULT_RG=$(az keyvault show -n kv-mckesson-dev01 --query resourceGroup -o tsv)   # may not be $RG: read it, do not assume
ID=/subscriptions/<sub>/resourceGroups/$RG/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-configurator-service-dev
terraform import 'module.workload_identity["configurator-service"].azurerm_user_assigned_identity.this' "$ID"
terraform import 'module.workload_identity["configurator-service"].azurerm_federated_identity_credential.this' "$ID/federatedIdentityCredentials/aks-dev"
terraform import 'module.workload_identity["configurator-service"].azurerm_role_assignment.this["key-vault"]' \
  /subscriptions/<sub>/resourceGroups/$VAULT_RG/providers/Microsoft.KeyVault/vaults/kv-mckesson-dev01/providers/Microsoft.Authorization/roleAssignments/<guid>
```

Then `plan`: the credential shows a replace (name `aks-dev` -> `<namespace>-configurator-service`), which is expected.

The first dev plan of each layer should list every resource as **"will be imported"**, with **tag updates
only** (the code adds `ManagedBy`/`Repo`, writes `TicketID` and drops "Phase2"). Anything else means the code
does not yet match Azure:

| The plan shows                           | Do                                                                                   |
| ---------------------------------------- | ------------------------------------------------------------------------------------ |
| an in-place change other than tags       | set that value in `envs/dev/*.tfvars` to what Azure has, plan again                  |
| "must be replaced", or a prevent_destroy error | the same: a setting fixed at creation differs. Never change Azure to match the code |
| a resource "will be created"             | something is missing from the import list or the settings, or it is meant to be new  |
| anything "will be destroyed"             | stop: do not apply                                                                   |

Likely first-round differences: subnets' `default_outbound_access_enabled`, the storage firewall and
containers (not read yet), the `onboard` database's collation. Not imported, on purpose: the current cluster
and everything tied to it (its VNet peering, its DNS zone link, its alerts and data collection rule, the
identities `aks-mckesson-onboarding-dev-uami` and `id-mckesson-onboarding-ci`, the Static Web App). Those
stay as they are; the current cluster's pieces go away with it after the cutover.

## Trying it before the bootstrap

**1. Checks and tests** (from `infra/terraform`). Nothing here talks to Azure. Run these first:

```powershell
terraform fmt -recursive                            # fixes formatting; CI runs fmt -check
terraform -chdir=modules/conventions init
terraform -chdir=modules/conventions test          # naming and tag rules, incl. dev's real names
foreach ($l in "10-foundation", "20-data", "30-cluster") {
  terraform -chdir=layers/$l init -backend=false
  terraform -chdir=layers/$l validate
}
```

**2. Dev's import plan with a throwaway local backend.** A plan only **reads** Azure (the resource group,
the resources to import); it changes nothing. This is how to work through the dev import (above) before
the state storage exists. Needs `az login` and read access to dev's resource group. **Plan only: never
`apply` with the local backend**, or dev's state ends up on a laptop. `backend_override.tf` is git-ignored.

```powershell
cd layers/10-foundation
'terraform { backend "local" {} }' | Set-Content backend_override.tf
$env:ARM_SUBSCRIPTION_ID = az account show --query id -o tsv
terraform init -reconfigure
terraform plan -var-file="../../envs/dev/common.tfvars" -var-file="../../envs/dev/foundation.tfvars"
Remove-Item backend_override.tf, terraform.tfstate* -ErrorAction SilentlyContinue; Remove-Item -Recurse .terraform
```

The same works for `20-data` (with `data.tfvars`).

Each layer's `.terraform.lock.hcl` is committed: it pins the provider version (azurerm 5.15.0) and holds its
checksums for every platform, so Windows laptops and Linux CI install the same build. Upgrade the provider on
purpose with `terraform init -upgrade` and commit the changed lock file.

**3. The workflow.** Push the branch and open a (draft) pull request into `feature/login-flow-customers`.
`terraform-plan.yml` runs fmt, validate, test and tflint; the plan job shows as skipped.

## CI

| Workflow                                                         | When                                    | Does                                                                     |
| ---------------------------------------------------------------- | --------------------------------------- | ------------------------------------------------------------------------ |
| [terraform-plan.yml](../../.github/workflows/terraform-plan.yml) | pull request touching `infra/terraform` | fmt, validate, test, tflint; then a plan of every QA layer in the run summary |

CI never applies: GitHub Environments (needed for an approval step and to limit who can use an apply
identity) are not available on this repository. Applies run from a laptop.

The plan job stays **off** until the repository variable `TF_AZURE_ENABLED` is `true`. Turning it on needs a
read-only plan identity in Azure trusted for this repository's pull requests (GitHub OIDC, no stored secret)
and these repository variables: `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID_QA`, `TF_PLAN_CLIENT_ID_QA`. Not set
up yet.

The workflow references actions by version tag. Pinning them to commit SHAs is stronger; do it when someone can
look the SHAs up.

**Deploys** (not Terraform) run from GitHub Actions as `id-github-deploy-<env>`, which `30-cluster` creates from
`github_deploy` in `envs/<env>/cluster.tfvars` ([modules/github-deploy-identity](modules/github-deploy-identity/README.md)):
it trusts one git ref, and may push to the environment's registry and change its app namespace, nothing else.
`terraform output github_deploy_variables` lists the GitHub variables it needs. The pipeline itself:
[infra/devops/docs/build-deploy-pipeline.md](../devops/docs/build-deploy-pipeline.md).

## Adding an app to the cluster

One entry in `envs/<env>/workloads.tfvars` (shape in the file). The plan shows the identity and the exact
permissions it gets. Put the identity's client ID (a `30-cluster` output) into the app's Helm values.

## Adding an Azure service

1. Write a module in `modules/<service>/` with the same inputs as the others (name, resource group, location,
   tags, Log Analytics ID) and its standards built in: diagnostic settings, firewall defaults, private access.
2. Add its name to `default_names` in `modules/conventions/main.tf`.
3. Call it from the right layer, behind a switch that is off by default (`enable_<service> = false`). Anything
   holding data goes in `20-data`; anything else goes in `10-foundation` or `30-cluster`.
4. Turn it on in `envs/qa/` (dev once it is managed by Terraform).

A new layer is only worth it for something with a different lifecycle, permissions or blast radius (e.g. a
future `40-edge` for Front Door, WAF and real DNS).

## QA deploy credential, made by hand on 2026-12-20 (import it before the next `30-cluster` apply for QA)

The QA deploy moved to the `qa-release` branch (`.github/workflows/qa-pipeline.yml`). The credential
`github-heads-qa-release` on `id-github-deploy-qa` was created with `az identity federated-credential create` (same name,
issuer, audience and subject the module gives it); `envs/qa/cluster.tfvars` already says `refs = ["refs/heads/qa-release"]`.
Terraform was not available on the machine that did it (HashiCorp's download is blocked there). So the next QA apply would
try to create a credential that exists. Import it first, in `layers/30-cluster` after `init` with QA's backend:

```bash
ID=/subscriptions/<sub>/resourceGroups/rg-mckesson-onboarding-account-qa/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-github-deploy-qa
terraform import 'module.github_deploy.azurerm_federated_identity_credential.this["refs/heads/qa-release"]' "$ID/federatedIdentityCredentials/github-heads-qa-release"
```

`github-heads-dev` was removed by hand on 2026-12-20, after the first green QA deploy from `qa-release` (run 50626612702), so the plan has nothing to destroy for it: if the state still lists it, the refresh drops it.

