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
                          └─ /wf-runner, /wf-runner/api ──> bff-internal ──> workflow-runner
                               (checks roles.manage;                 (the runner page, the controller and
                                adds the person's tenants)            the executor; manual adapters, mock rules)
```

## What each piece needs

| Piece | Dev | QA | Where it is defined |
| --- | --- | --- | --- |
| Identities (one per app) | `id-bff-internal-dev` (by hand, earlier); `id-workflow-runner-dev`, `id-onboard-rules-dev`, `id-onboard-mcp-dev` (by hand, 2026-12-13) | **built by Terraform** | `infra/terraform/envs/<env>/workloads.tfvars`: one entry per app gives the identity, its federated credential and Key Vault read access |
| Runner page allowed | `ENVIRONMENT=dev` | `ENVIRONMENT=qa` | worker `RUNNER_ENVIRONMENTS` in `app/config.py` (`local`, `dev`, `qa`; anything else refuses to start with `WORKER_TEST_UI=true`) |
| Worker switches | `values-workflow-dev.yaml` | a QA copy of it (not written yet) | `WORKER_TEST_UI` true; `WORKER_ENGINE=temporal` (overlay `values-workflow-temporal-dev.yaml`); `WORKER_ADAPTERS=manual`; `WORKER_RULES=mock` |
| Staff API switches | `values-staff-dev.yaml` | a QA copy (not written yet) | `WF_RUNNER_UI=true`, `WORKFLOW_RUNNER_URL`, `WORKFLOW_RUNNER_TOKEN` |
| Ingress route | `internalIngress.wfRunner: true` | the same | chart `templates/internal-ingress.yaml` |
| Workflow definitions | not loaded yet | not loaded | `infra/devops/jobs/workflow-seed.yaml` (writes to the database) |
| An Admin user | not checked | not checked | a pre-provisioned staff user with the `portal.admin` role |
| Staff host: DNS, TLS, Okta | `mck.dev-bounteous.com` (the customer app is parked there, `ingress.customerRoutes: false`) | not decided | outside Terraform and this repo (IT, certificate, Okta admin) |

## Key Vault secrets (names only; values are made up at setup and never stored in the repo)

The same names with `qa-` instead of `dev-` in QA's vault (`kv-mckesson-onboard-qa`).

| Secret | Used by | Content |
| --- | --- | --- |
| `dev-workflow-runner-tokens` | workflow-runner (`WORKFLOW_RUNNER_TOKENS`) | JSON `{"bff-internal": "<key>", "bff-customer": "<key>"}`, each key 24+ characters |
| `dev-customer-workflow-runner-token` | bff-customer (`WORKFLOW_RUNNER_TOKEN`; also set `WORKFLOW_RUNNER_URL`) | the same `<key>` as a new `bff-customer` entry in `dev-workflow-runner-tokens`. The customer BFF refuses to start outside local without `WORKFLOW_RUNNER_URL` and this secret: create the secret before this release is deployed |
| `dev-staff-workflow-runner-token` | bff-internal (`WORKFLOW_RUNNER_TOKEN`) | the same `<key>` as the `bff-internal` entry above |
| `dev-workflow-runner-user-service-token`, `dev-workflow-runner-case-service-token` | workflow-runner (`USER_SERVICE_TOKEN`, `CASE_SERVICE_TOKEN`) | the runner's own keys at user-service and case-service. The runner refuses to start without them: create them first. See `case-service-wiring.md` |
| `dev-database-url` | worker, bff-internal, rules, and the rest | the shared database URL (already there) |
| `dev-onboard-rules-tokens`, `dev-onboard-mcp-service-key`, `dev-onboard-mcp-client-tokens` | rule service and MCP (not on the runner path) | see `values-rules-dev.yaml` |

**Dev and QA: the customer BFF needs `WORKFLOW_RUNNER_URL` and `WORKFLOW_RUNNER_TOKEN`.** It refuses to start without them in every environment except local and `prod`/`production` (so `dev`, `qa`, a new `stage`, a typo, or an unset `ENVIRONMENT` all refuse), so a missing pair is a crash-looping pod, not a warning. They are set in the files the pipelines use (`values-customer-okta-dev.yaml`, `values-customer-okta-qa.yaml`) and in the skeletons that start new dev or QA-like environments (`values-dev.yaml`, `values-qa.yaml`, and `values-internal-dev.yaml`, whose token must be in the existing `bff-customer-env` Secret). Each environment also needs the Key Vault secrets (`<env>-customer-workflow-runner-token` and a `bff-customer` entry in `<env>-workflow-runner-tokens`); they are created by hand, they are not in Terraform (no Key Vault secret is: `infra/terraform` creates the vaults and identities, never a secret value, so a secret value should not go into its state either).

> **Follow-up (open a ticket before the next environment rebuild):** because the customer BFF now refuses to start in `dev` and `qa` without the pair, a rebuilt environment crash-loops until both secrets exist. Until the secrets are created by a script or pipeline step (generate the token, write `<env>-customer-workflow-runner-token`, add the `bff-customer` entry to `<env>-workflow-runner-tokens`), the rebuild runbook must include these two steps before the BFF is deployed.
 **Production** has no runner, so the BFF starts without the pair: it logs an ERROR at start-up (`bounce_forwarding_not_configured`) and each bounce it cannot pass on as `bounce_not_forwarded` with the Okta event id. `values-prod.yaml` sets neither variable and mounts no runner secret (a mount of a missing secret would keep the pod from starting). When a production runner exists, add `WORKFLOW_RUNNER_URL` and the secret `prod-customer-workflow-runner-token` (the same key as a `bff-customer` entry of `prod-workflow-runner-tokens`) to `values-prod.yaml`.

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
