# The workflow runner in dev and QA

The outcome: a person with the **Admin** role (`portal.admin`, which holds `roles.manage`) opens the workflow runner
from the staff app (`bff-internal`) and runs a workflow end to end. This page lists everything that has to exist for
that, per environment, and where each piece comes from, so that QA is built from code and not from what was done by
hand in dev.

**Rule:** anything created in Azure by hand is added to `infra/terraform` at once, for dev and QA. Terraform holds no
secret values, so secrets are listed here by name.

## The chain

```
Admin ── browser ──> staff host ──> web-internal (the portal)
                          │
                          └─ /wf-runner, /wf-runner/api ──> bff-internal ──> workflow-worker
                               (checks roles.manage;                 (the runner page, the controller and
                                adds the person's tenants)            the executor; manual adapters, mock rules)
```

## What each piece needs

| Piece | Dev | QA | Where it is defined |
| --- | --- | --- | --- |
| Identities (one per app) | `id-bff-internal-dev`, `id-workflow-worker-dev` (by hand, earlier); `id-onboard-rules-dev`, `id-onboard-mcp-dev` (by hand, 2026-12-13) | **built by Terraform** | `infra/terraform/envs/<env>/workloads.tfvars`: one entry per app gives the identity, its federated credential and Key Vault read access |
| Runner page allowed | `ENVIRONMENT=dev` | `ENVIRONMENT=qa` | worker `RUNNER_ENVIRONMENTS` in `app/config.py` (`local`, `dev`, `qa`; anything else refuses to start with `WORKER_TEST_UI=true`) |
| Worker switches | `values-workflow-dev.yaml` | a QA copy of it (not written yet) | `WORKER_TEST_UI`, `WORKER_CONSUMER_ENABLED`, `WORKER_EXECUTOR_ENABLED` true; `WORKER_ADAPTERS=manual`; `WORKER_RULES=mock` |
| Staff API switches | `values-staff-dev.yaml` | a QA copy (not written yet) | `WF_RUNNER_UI=true`, `WORKFLOW_WORKER_URL`, `WORKFLOW_WORKER_TOKEN` |
| Ingress route | `internalIngress.wfRunner: true` | the same | chart `templates/internal-ingress.yaml` |
| Workflow definitions | not loaded yet | not loaded | `infra/devops/jobs/workflow-seed.yaml` (writes to the database) |
| An Admin user | not checked | not checked | a pre-provisioned staff user with the `portal.admin` role |
| Staff host: DNS, TLS, Okta | **missing** (`mck-staff.dev-bounteous.com`) | not decided | outside Terraform and this repo (IT, certificate, Okta admin) |

## Key Vault secrets (names only; values are made up at setup and never stored in the repo)

The same names with `qa-` instead of `dev-` in QA's vault (`kv-mckesson-onboard-qa`).

| Secret | Used by | Content |
| --- | --- | --- |
| `dev-workflow-worker-tokens` | workflow-worker (`WORKFLOW_WORKER_TOKENS`) | JSON `{"bff-internal": "<key>"}`, each key 24+ characters |
| `dev-staff-workflow-worker-token` | bff-internal (`WORKFLOW_WORKER_TOKEN`) | the same `<key>` as the `bff-internal` entry above |
| `dev-database-url` | worker, bff-internal, rules, and the rest | the shared database URL (already there) |
| `dev-onboard-rules-tokens`, `dev-onboard-mcp-service-key`, `dev-onboard-mcp-client-tokens` | rule service and MCP (not on the runner path) | see `values-rules-dev.yaml` |

`dev-workflow-worker-token` (singular) belonged to the first worker image; the worker no longer reads it.

## Doing it in QA

1. Apply `30-cluster` for QA (`bash infra/terraform/scripts/run-layer.sh qa 30-cluster plan`, then `apply`): the plan
   should show only the new identities, federated credentials and Key Vault role assignments of `bff-internal`,
   `workflow-worker`, `onboard-rules` and `onboard-mcp`. Anyone who applies needs Owner on QA's resource group.
2. Create the secrets above in QA's vault.
3. Write the QA values files from the dev ones (identity client IDs from `terraform output
   workload_identity_client_ids`, QA's hostnames) and list them in `EXTRA_RELEASES` in `environments/qa.conf`.
4. Run the workflow seed job, create the Admin user, and register the staff host (DNS, certificate, Okta).

Changes made by hand in Azure for this work, and their Terraform:

| By hand | In Terraform |
| --- | --- |
| identities `id-onboard-rules-dev`, `id-onboard-mcp-dev` and federated credential `aks-dev` on each | `workloads` entries `onboard-rules`, `onboard-mcp` (dev and QA) |
| Key Vault secrets `dev-workflow-worker-tokens`, `dev-staff-workflow-worker-token` | none by rule; listed above |
| a temporary Key Vault firewall rule for one IP | none: removed again, the allowlist is as before |
