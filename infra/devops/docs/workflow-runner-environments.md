# The workflow runner in dev and QA

The outcome: a person with the **Admin** role (`portal.admin`, which holds `roles.manage`) opens the workflow runner
from the staff app (`bff-internal`) and runs a workflow end to end. This page lists everything that has to exist for
that, per environment, and where each piece comes from, so that QA is built from code and not from what was done by
hand in dev.

**Rule:** anything created in Azure by hand is added to `infra/terraform` at once, for dev and QA. Terraform holds no
secret values, so secrets are listed here by name.

> **DO THESE FIRST, IN THIS ORDER, before merging to `dev` (copy this box into the PR description).**
> `dev.conf` deploys `onboarding-workflow` and `onboarding-staff` on every push to `dev`; they now need the items below,
> or the worker crash-loops (it refuses to start without `USER_SERVICE_*` and `CONFIGURATOR_SERVICE_*`).
>
> 1. Identity `id-configurator-service-dev` with its federated credential: **DONE by hand** (2026-12-20). Run
>    nothing to import today (dev has no Terraform state yet); include the identity, the credential and the role assignment of step 2 in the planned dev import (`infra/terraform/README.md`).
> 2. Role `Key Vault Secrets User` on `kv-mckesson-dev01` for that identity (principalId `d677978c-7b71-481e-9588-c8ed7506fef0`):
>    **DONE by hand** (2026-12-20, using the Owner role activated for one hour in PIM). Terraform will manage it too (`key_vault = "secrets_user"`): include it in the dev import.
> 3. The five secrets: **DONE** (values never in the repo). The `workflow-runner` and `configurator-service` entries of
>    `dev-user-service-tokens` were added by hand and then **REMOVED again on 2026-12-20**, because the user-service image
>    now in dev refuses unknown callers and would crash-loop on a restart. The key values still exist as the secrets
>    `dev-workflow-runner-user-service-token` and `dev-configurator-service-user-service-token`.
> 4. Deploy the **new user-service image first**; then **add the two entries back** to `dev-user-service-tokens` (copy
>    the values from those two secrets, never into a file or git), and only then restart user-service so it reads them.
> 5. `onboarding-configurator=values-configurator-dev.yaml` is now the FIRST entry of `EXTRA_RELEASES` in
>    `environments/dev.conf` (edited 2026-12-20, uncommitted: it takes effect with the next push to `dev`, so push only
>    after steps 3 and 4 are done).
> 6. Deploy in this order: user-service, configurator-service, workflow-runner, staff (bff-internal).
>    **Warning about `dev.conf`:** a push to `dev` deploys the main release (it carries user-service), then
>    `onboarding-workflow`, then `onboarding-staff`. Until step 5 is done there is NO configurator-service, so the new
>    runner answers 503 `config_unavailable` on every call that needs the workflow definition, and 503
>    `identity_unavailable` until user-service runs the new image and has been restarted (step 4). Either do steps 2, 4
>    and 5 before the push, or hold the push to `dev`. The order in `dev.conf` is left as is: it puts the runner before
>    the staff app because the staff app calls it by name.
> 7. After the deploy, revoke the runner role's grants on `config` and `onboard` (it needs `runtime` only).

## The chain

```
Admin ── browser ──> staff host ──> web-internal (the portal)
                          │
                          └─ /wfr ──> bff-internal ──> workflow-runner  (the console APIs, the controller and the
                               (checks roles.manage;    │            executor; manual adapters, mock rules)
                                adds the person's        │               │  reads `runtime` only; asks
                                tenants)                 │               ├─> user-service (tenants, users, roles, permissions: `onboard`)
                                                         │               └─> configurator-service (workflow definition and catalogues: `config`)
                                                         └─ /wfr/configurator ──> configurator-service
```

Three services own three schemas: **workflow-runner** `runtime`, **user-service** `onboard`, **configurator-service**
`config` (rules stay in the rule service). The runner has no SQL on `config` or `onboard`; tests fail if it ever does.

## What each piece needs

| Piece | Dev | QA | Where it is defined |
| --- | --- | --- | --- |
| Identities (one per app) | `id-bff-internal-dev` (by hand, earlier); `id-workflow-runner-dev`, `id-onboard-rules-dev`, `id-onboard-mcp-dev` (by hand, 2026-12-13) | **built by Terraform** | `infra/terraform/envs/<env>/workloads.tfvars`: one entry per app gives the identity, its federated credential and Key Vault read access |
| Console APIs allowed | `ENVIRONMENT=dev` | `ENVIRONMENT=qa` | worker `RUNNER_ENVIRONMENTS` in `app/config.py` (`local`, `dev`, `qa`; anything else refuses to start with `WORKER_CONSOLE_API=true`) |
| Worker switches | `values-workflow-dev.yaml` | a QA copy of it (not written yet) | `WORKER_CONSOLE_API`, `WORKER_CONSUMER_ENABLED`, `WORKER_EXECUTOR_ENABLED` true; `WORKER_ADAPTERS=manual`; `WORKER_RULES=mock` |
| Staff API switches | `values-staff-dev.yaml` | a QA copy (not written yet) | `WF_RUNNER_UI=true`, `WORKFLOW_RUNNER_URL`, `WORKFLOW_RUNNER_TOKEN`, `CONFIGURATOR_SERVICE_URL`, `CONFIGURATOR_SERVICE_TOKEN` |
| Configurator-service | `values-configurator-dev.yaml` (own release `onboarding-configurator`; not deployable until its identity exists) | a QA copy (not written yet) | the section at the end of this page; image in `environments/images.json` |
| Ingress route | `internalIngress.wfRunner: true` | the same | chart `templates/internal-ingress.yaml` |
| Workflow definitions | not loaded yet | not loaded | `infra/devops/jobs/workflow-seed.yaml` (writes to the database) |
| An Admin user | not checked | not checked | a pre-provisioned staff user with the `portal.admin` role |
| Staff host: DNS, TLS, Okta | `mck.dev-bounteous.com` (the customer app is parked there, `ingress.customerRoutes: false`) | not decided | outside Terraform and this repo (IT, certificate, Okta admin) |

## Key Vault secrets (names only; values are made up at setup and never stored in the repo)

The same names with `qa-` instead of `dev-` in QA's vault (`kv-mckesson-onboard-qa`).

| Secret | Used by | Content |
| --- | --- | --- |
| `dev-workflow-runner-tokens` | workflow-runner (`WORKFLOW_RUNNER_TOKENS`) | JSON `{"bff-internal": "<key>"}`, each key 24+ characters |
| `dev-workflow-runner-user-service-token` | workflow-runner (`USER_SERVICE_TOKEN`) | its own key at the user-service, 24+ characters; the same value is the `"workflow-runner"` entry of `dev-user-service-tokens` (dev: re-add only after the new user-service image is out; see the box above) |
| `dev-staff-workflow-runner-token` | bff-internal (`WORKFLOW_RUNNER_TOKEN`) | the same `<key>` as the `bff-internal` entry above |
| `dev-configurator-service-tokens` | configurator-service (`CONFIGURATOR_SERVICE_TOKENS`) | JSON `{"bff-internal": "<key>", "workflow-runner": "<key>"}`, each key 24+ characters |
| `dev-configurator-service-user-service-token` | configurator-service (`USER_SERVICE_TOKEN`) | its own key at the user-service, 24+ characters; the same value is the `"configurator-service"` entry of `dev-user-service-tokens` (dev: currently absent, re-add only after the new user-service image is out; deploy the new user-service image, then restart it; see the box at the top) |
| `dev-workflow-runner-configurator-token` | workflow-runner (`CONFIGURATOR_SERVICE_TOKEN`) | the same `<key>` as the `workflow-runner` entry of `dev-configurator-service-tokens` |
| `dev-staff-configurator-token` | bff-internal (`CONFIGURATOR_SERVICE_TOKEN`) | the same `<key>` as the `bff-internal` entry of `dev-configurator-service-tokens` |
| `dev-database-url` | worker, bff-internal, rules, and the rest | the shared database URL (already there) |
| `dev-onboard-rules-tokens`, `dev-onboard-mcp-service-key`, `dev-onboard-mcp-client-tokens` | rule service and MCP (not on the runner path) | see `values-rules-dev.yaml` |

The service was called `workflow-worker` until 2026-12-13. Its old Azure resources are no longer used and can be retired
once the renamed releases are running: identity `id-workflow-worker-dev`, and the secrets `dev-workflow-worker-tokens`,
`dev-staff-workflow-worker-token` and `dev-workflow-worker-token` (the last belonged to the first image and is not read by
anything now). The environment variables `WORKFLOW_WORKER_URL`, `WORKFLOW_WORKER_TOKEN` and `WORKFLOW_WORKER_TOKENS` became
`WORKFLOW_RUNNER_*`.

## Doing it in QA

1. Apply `30-cluster` for QA (`bash infra/terraform/scripts/run-layer.sh qa 30-cluster plan`, then `apply`): the plan
   should show only the new identities, federated credentials and Key Vault role assignments of `bff-internal`,
   `workflow-runner`, `onboard-rules` and `onboard-mcp`. Anyone who applies needs Owner on QA's resource group.
2. Create the secrets above in QA's vault.
3. Write the QA values files from the dev ones (identity client IDs from `terraform output
   workload_identity_client_ids`, QA's hostnames) and list them in `EXTRA_RELEASES` in `environments/qa.conf`.
4. Run the workflow seed job, create the Admin user, and register the staff host (DNS, certificate, Okta).

Changes made by hand in Azure for this work, and their Terraform:

| By hand | In Terraform |
| --- | --- |
| identities `id-workflow-runner-dev`, `id-onboard-rules-dev`, `id-onboard-mcp-dev` and federated credential `aks-dev` on each | `workloads` entries `workflow-runner`, `onboard-rules`, `onboard-mcp` (dev and QA) |
| role `Key Vault Secrets User` for `id-workflow-runner-dev` on `kv-mckesson-dev01` (granted with a temporary Owner activation) | the same `workloads` entry: its `key_vault = "secrets_user"` creates it |
| Key Vault secrets `dev-workflow-runner-tokens`, `dev-staff-workflow-runner-token` (copied from the `-worker-` ones) | none by rule; listed above |
| a temporary Key Vault firewall rule for one IP | none: removed again, the allowlist is as before |

## The configurator-service, the renames and the database roles

**New service `configurator-service`** (`services/mckesson-onboard-configurator-service`, port 8010, internal only,
`/ready` and `/health`). It owns the `config` schema (workflow definitions, event catalogue, parameters, data
dictionary, adapters, templates, SLA, reason codes) and the Configurator (`/configurator/**`). Callers: `workflow-runner`
(a read API; answers carry `ETag`/`Cache-Control`) and `bff-internal` (the Configurator, which asks the user-service for
`configurator.access` on every call). Rules stay in the rule service. Image `configurator-service`
(`environments/images.json`), Helm release `onboarding-configurator` (`values-configurator-dev.yaml`), a Terraform
`workloads` entry for dev and QA (identity `id-configurator-service-<env>`).

Deploy order: **configurator-service and user-service before the workflow-runner and bff-internal**: the runner
answers 503 `config_unavailable` / `identity_unavailable` while either is down.

**What DevOps must create or rename by hand for this branch** (names, never values):

| What | Where |
| --- | --- |
| Identity `id-configurator-service-<env>`, federated to ServiceAccount `configurator-service`, `Key Vault Secrets User` (the Terraform entry above creates it in QA; by hand or Terraform in dev) | Azure / `workloads.tfvars` |
| The five secrets listed above for configurator-service, plus `<env>-workflow-runner-user-service-token` with the `"workflow-runner"` and `"configurator-service"` entries of `<env>-user-service-tokens` (dev: re-add only after the new user-service image is out; see the box at the top) | Key Vault |
| Env var `WORKER_TEST_UI` -> `WORKER_CONSOLE_API` on the worker (a deployment still setting the old name to `true` refuses to start) | `values-workflow-dev.yaml` |
| New worker settings `USER_SERVICE_URL`, `USER_SERVICE_TOKEN`, `CONFIGURATOR_SERVICE_URL`, `CONFIGURATOR_SERVICE_TOKEN` | `values-workflow-dev.yaml` |
| New bff-internal settings `CONFIGURATOR_SERVICE_URL`, `CONFIGURATOR_SERVICE_TOKEN` | `values-staff-dev.yaml` |
| Ingress path `/wf-runner` -> `/wfr` (redeploy the ingress) | chart `internal-ingress.yaml` |
| `onboarding-configurator=values-configurator-dev.yaml` is the first entry of `EXTRA_RELEASES` in `environments/dev.conf` (listed first, before the worker and the staff app) | `environments/dev.conf` |

**Database roles** (all services share one database today; grants make the boundary real):

| Role of | Needs | Does not need |
| --- | --- | --- |
| workflow-runner | `runtime` (read and write) and what its foreign keys reference | `config`, `onboard` |
| configurator-service | `config` (read and write) | `runtime`, `onboard` |
| user-service | `onboard` | `runtime`, `config` |

After the three services are deployed and checked: **revoke the workflow-runner role's grants on `config` and `onboard`**,
so that a regression fails loudly. Not done yet; it is an ops step.
