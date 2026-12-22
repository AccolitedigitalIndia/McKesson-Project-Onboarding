# The workflow runner in dev and QA

The outcome: a person with the **Admin** role (`portal.admin`, which holds `roles.manage`) opens the workflow runner
from the staff app (`bff-internal`) and runs a workflow end to end. This page lists everything that has to exist for
that, per environment, and where each piece comes from, so that QA is built from code and not from what was done by
hand in dev.

**Rule:** anything created in Azure by hand is added to `infra/terraform` at once, for dev and QA. Terraform holds no
secret values, so secrets are listed here by name.

> **DEPLOY PLAN: BEFORE THE PUSH, THE PUSH, AFTER THE PUSH (copy this box into the PR description).**
> **Nothing deploys until these changes reach `dev`.** The pipeline (`.github/workflows/deploy.yml`) deploys only pushes to
> `ALLOWED_REF` (`refs/heads/dev`, `environments/dev.conf`), and this change set targets `dev` (merging it is the push).
>
> **Before the push** (all DONE by hand on 2026-12-20; nothing here needs a deploy):
> 1. Identity `id-configurator-service-dev` with its federated credential `aks-dev`. Dev has no Terraform state yet, so
>    nothing to import today: it joins the planned dev import (`infra/terraform/README.md`).
> 2. Role `Key Vault Secrets User` on `kv-mckesson-dev01` for that identity (principalId `d677978c-7b71-481e-9588-c8ed7506fef0`),
>    granted with a temporary Owner activation. Terraform will manage it too (`key_vault = "secrets_user"`): include it in the dev import.
> 3. The five new secrets of this feature (values never in the repo; `dev-database-url` is shared and already existed). The `workflow-runner` and `configurator-service` entries of
>    `dev-user-service-tokens` are **deliberately ABSENT** (added by hand, then removed on 2026-12-20). **Do NOT add them
>    before the push:** the user-service image running in dev refuses unknown callers and would crash-loop on any restart,
>    taking bff-customer and invitation-service with it. Their key values are kept in the secrets
>    `dev-workflow-runner-user-service-token` and `dev-configurator-service-user-service-token`.
> 4. **An active internal `portal.admin` must exist in dev**, or flow v2.2 is not loaded: `WFR_0005` needs one as the
>    approver, and without one it logs `workflow_release_skipped reason=no_approver`, records itself and loads nothing,
>    **while the deploy still shows green**. Check (read-only, on the shared database):
>
>    ```sql
>    SELECT u.uid, u.created_at FROM onboard."user" u
>    JOIN onboard.user_group ug ON ug.user_uid = u.uid
>    JOIN onboard.auth_group g ON g.uid = ug.group_uid
>    WHERE g.group_name = 'portal.admin' AND u.user_type = 'internal' AND u.status = 'active'
>    ORDER BY u.created_at, u.uid LIMIT 1;
>    ```
>
>    No row: create one first (`python -m session_login.import_cli`), or run the retry Job after the push (see "After the
>    merge: verify v2.2 on dev"). The migration `PWLOGIN_0004` (dev and QA) also creates role test users, among them an
>    administrator; that account would be the approver of record.
>
> **The push to `dev`** deploys, in this order: (a) the main release `onboarding` (it carries user-service, now on the
> new image; `helm --wait` finishes before the next step), then (b) the extra releases of `EXTRA_RELEASES` in `dev.conf`:
> `onboarding-configurator`, `onboarding-workflow`, `onboarding-staff`, **all at once, in parallel**
> (`releases.sh deploy-extra`). Only "main first" is enforced; there is no order between the extras. The runner and the
> staff app do not crash-loop while the configurator or user-service is not ready yet (they call them per request, not at
> start-up): they answer 503 `config_unavailable` / `identity_unavailable` until those are up.
>
> **The window between the migration and the new images:** the `db-migrate` Job runs before the Helm releases, so `WFR_0005`
> makes version 4 current and `WFV22_0001` widens the action check while the OLD runner image still serves. A case started in
> that window runs version 4 on an image that does not know `complete_tasks` or the new steps. **Do not start cases in dev
> while the pipeline runs** (a few minutes); dev only.
>
> **After the push** (needs the new user-service image, which the push just deployed):
> 4. Add the `workflow-runner` and `configurator-service` entries to `dev-user-service-tokens` (values from the two secrets
>    named above; never into a file or git), then **restart user-service** so it reads them. Until then every runner and
>    configurator call that needs a user answers 503 `identity_unavailable`, and `helm --wait` still passes (readiness
>    is only `SELECT 1`), so a green deploy does not prove this step is done.
> 5. Check `/ready` of the configurator-service and the workflow-runner (`kubectl -n bounteous-mack-onboard-dev rollout
>    status deploy/configurator-service deploy/workflow-runner`, then a console call that is not 503).
> 6. **Smoke test that proves the two caller entries work** (a green pipeline does not): sign in to the staff app as the
>    Admin and (a) open the Workflow Test Console's Configurator tab (`GET /wfr/configurator/workflows`: it needs the
>    configurator-service, which asks user-service for `configurator.access`), and (b) start a case in the WFC (the runner
>    resolves the people through user-service). Any 503 `identity_unavailable` means step 4 is not done or user-service was
>    not restarted. This is not automated in `deploy.yml`: the calls need a staff session.
>
> **Rollback of user-service:** before `helm rollback` of user-service (or the main release) to an image that does not
> know the two callers, **remove those two entries from `dev-user-service-tokens` first**; the old image crash-loops on
> an unknown caller name. `deploy.yml` does not guard this (a pre-check cannot know which entries the secret holds
> without reading it), so it stays a manual rule; the same applies to a rebuild of dev from an old image set.
>
> Not part of this checklist: the runner has no database role of its own yet, so there are no grants to revoke (see
> "Database boundary" at the end of this page).

## The chain

The proxy gate is `roles.manage` or `wf_runner.access`; `/wfr/configurator` also needs `configurator.access`.

```
Admin ── browser ──> staff host ──> web-internal (the portal)
                          │
                          └─ /wfr ──> bff-internal ──> workflow-runner  (the console APIs, the controller and the
                               (checks the gate         │            executor; manual adapters, mock rules)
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
| Identities (one per app) | `id-bff-internal-dev` (by hand, earlier); `id-workflow-runner-dev`, `id-onboard-rules-dev`, `id-onboard-mcp-dev` (by hand, 2026-12-13); `id-configurator-service-dev` (by hand, 2026-12-20, credential `aks-dev`, role `Key Vault Secrets User`); `id-case-service-dev` (by hand, 2026-12-22, credential `aks-dev`, role `Key Vault Secrets User`) | **built by Terraform** | `infra/terraform/envs/<env>/workloads.tfvars`: one entry per app gives the identity, its federated credential and Key Vault read access |
| Console APIs allowed | `ENVIRONMENT=dev` | `ENVIRONMENT=qa` | worker `RUNNER_ENVIRONMENTS` in `app/config.py` (`local`, `dev`, `qa`; anything else refuses to start with `WORKER_CONSOLE_API=true`) |
| Worker switches | `values-workflow-dev.yaml` | `values-workflow-qa.yaml` (release `onboarding-workflow`, in `qa.conf`) | `WORKER_CONSOLE_API` true; `WORKER_ENGINE=temporal` (overlay `values-workflow-temporal-dev.yaml`); `WORKER_ADAPTERS=manual`; `WORKER_RULES=mock` |
| Staff API switches | `values-staff-dev.yaml` | `values-staff-qa.yaml` exists (release `onboarding-staff`, already in `EXTRA_RELEASES` of `qa.conf`) but sets none of `WF_RUNNER_UI`, `WORKFLOW_RUNNER_URL/TOKEN`, `CONFIGURATOR_SERVICE_URL/TOKEN` | `WF_RUNNER_UI=true`, `WORKFLOW_RUNNER_URL`, `WORKFLOW_RUNNER_TOKEN`, `CONFIGURATOR_SERVICE_URL`, `CONFIGURATOR_SERVICE_TOKEN` |
| Configurator-service | `values-configurator-dev.yaml` (own release `onboarding-configurator`, listed in `EXTRA_RELEASES` of `dev.conf`; live once the push reaches `dev`) | `values-configurator-qa.yaml` (release `onboarding-configurator`; client ID filled in after step 1 of "QA today") | the section at the end of this page; image in `environments/images.json` |
| Ingress route | `internalIngress.wfRunner: true` (`/wfr`); `/workflow` (task assign, case views) is always routed to bff-internal | QA's staff ingress routes `/workflow` to bff-internal too, and `/wfr` (`internalIngress.wfRunner: true`) | chart `templates/internal-ingress.yaml` |
| Workflow definitions | not loaded yet | not loaded | `infra/devops/jobs/workflow-seed.yaml` (writes to the database) |
| An Admin user | **required before the push** (the SQL is in the box at the top): without an active internal `portal.admin`, `WFR_0005` loads nothing and the deploy stays green | not checked | a pre-provisioned staff user with the `portal.admin` role |
| Staff host: DNS, TLS, Okta | `mck.dev-bounteous.com` (the customer app is parked there, `ingress.customerRoutes: false`) | not decided | outside Terraform and this repo (IT, certificate, Okta admin) |

## Key Vault secrets (names only; values are made up at setup and never stored in the repo)

The same names with `qa-` instead of `dev-` in QA's vault (`kv-mckesson-onboard-qa`).

| Secret | Used by | Content |
| --- | --- | --- |
| `dev-workflow-runner-tokens` | workflow-runner (`WORKFLOW_RUNNER_TOKENS`) | JSON `{"bff-internal": "<key>", "bff-customer": "<key>"}`, each key 24+ characters |
| `dev-customer-workflow-runner-token` | bff-customer (`WORKFLOW_RUNNER_TOKEN`; also set `WORKFLOW_RUNNER_URL`) | the same `<key>` as a new `bff-customer` entry in `dev-workflow-runner-tokens`. The customer BFF refuses to start outside local without `WORKFLOW_RUNNER_URL` and this secret: create the secret before this release is deployed |
| `dev-workflow-runner-user-service-token` | workflow-runner (`USER_SERVICE_TOKEN`) | its own key at the user-service, 24+ characters; the same value is the `"workflow-runner"` entry of `dev-user-service-tokens` (dev: re-add only after the new user-service image is out; see the box above) |
| `dev-staff-workflow-runner-token` | bff-internal (`WORKFLOW_RUNNER_TOKEN`) | the same `<key>` as the `bff-internal` entry above |
| `dev-workflow-runner-user-service-token`, `dev-workflow-runner-case-service-token` | workflow-runner (`USER_SERVICE_TOKEN`, `CASE_SERVICE_TOKEN`) | the runner's own keys at user-service and case-service. The runner refuses to start without them: create them first. See `case-service-wiring.md` |
| `dev-configurator-service-tokens` | configurator-service (`CONFIGURATOR_SERVICE_TOKENS`) | JSON `{"bff-internal": "<key>", "workflow-runner": "<key>"}`, each key 24+ characters |
| `dev-configurator-service-user-service-token` | configurator-service (`USER_SERVICE_TOKEN`) | its own key at the user-service, 24+ characters; the same value is the `"configurator-service"` entry of `dev-user-service-tokens` (dev: currently absent, re-add only after the new user-service image is out; deploy the new user-service image, then restart it; see the box at the top) |
| `dev-workflow-runner-configurator-token` | workflow-runner (`CONFIGURATOR_SERVICE_TOKEN`) | the same `<key>` as the `workflow-runner` entry of `dev-configurator-service-tokens` |
| `dev-staff-configurator-token` | bff-internal (`CONFIGURATOR_SERVICE_TOKEN`) | the same `<key>` as the `bff-internal` entry of `dev-configurator-service-tokens` |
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
   workload_identity_client_ids`, QA's hostnames) and **add** them to `EXTRA_RELEASES` in `environments/qa.conf` (the line already
   lists `onboarding-staff` and `onboarding-rules`: keep those two).
4. Run the workflow seed job, create the Admin user, and register the staff host (DNS, certificate, Okta).

Changes made by hand in Azure for this work, and their Terraform:

| By hand | In Terraform |
| --- | --- |
| identities `id-workflow-runner-dev`, `id-onboard-rules-dev`, `id-onboard-mcp-dev` and federated credential `aks-dev` on each | `workloads` entries `workflow-runner`, `onboard-rules`, `onboard-mcp` (dev and QA) |
| role `Key Vault Secrets User` for `id-workflow-runner-dev` on `kv-mckesson-dev01` (granted with a temporary Owner activation) | the same `workloads` entry: its `key_vault = "secrets_user"` creates it |
| Key Vault secrets `dev-workflow-runner-tokens`, `dev-staff-workflow-runner-token` (copied from the `-worker-` ones) | none by rule; listed above |
| identity `id-configurator-service-dev` and its federated credential `aks-dev` (2026-12-20) | `workloads` entry `configurator-service` (dev and QA); the hand-made credential is named `aks-dev`, the module names it `<namespace>-<service_account>`, so the first plan replaces it |
| role `Key Vault Secrets User` for `id-configurator-service-dev` on `kv-mckesson-dev01` (granted with a temporary Owner activation) | the same `workloads` entry (`key_vault = "secrets_user"`) |
| identity `id-case-service-dev` and its federated credential `aks-dev` (2026-12-22, MPL-1280) | `workloads` entry `case-service` (dev and QA, added by PR 89); the hand-made credential is named `aks-dev`, the module names it `<namespace>-<service_account>`, so the first plan replaces it |
| role `Key Vault Secrets User` for `id-case-service-dev` on `kv-mckesson-dev01` | the same `workloads` entry (`key_vault = "secrets_user"`) |
| Key Vault secrets `dev-case-service-tokens`, `dev-workflow-runner-case-service-token` (2026-12-22) | none by rule; see `case-service-wiring.md` (PR 89) |
| a temporary Key Vault firewall rule for one IP | none: removed again, the allowlist is as before |

## The configurator-service, the renames and the database roles

**New service `configurator-service`** (`services/mckesson-onboard-configurator-service`, port 8010, internal only,
`/ready` and `/health`). It owns the `config` schema (workflow definitions, event catalogue, parameters, data
dictionary, adapters, templates, SLA, reason codes) and the Configurator (`/configurator/**`). Callers: `workflow-runner`
(a read API; answers carry `ETag`/`Cache-Control`) and `bff-internal` (the Configurator, which asks the user-service for
`configurator.access` on every call). Rules stay in the rule service. Image `configurator-service`
(`environments/images.json`), Helm release `onboarding-configurator` (`values-configurator-dev.yaml`), a Terraform
`workloads` entry for dev and QA (identity `id-configurator-service-<env>`).

Deploy order is **not enforced**: the main release (user-service) goes first and `helm --wait` finishes, then the extra
releases (configurator-service, workflow-runner, staff) start in parallel. The runner and bff-internal start without
their dependencies (no crash-loop) and answer 503 `config_unavailable` / `identity_unavailable` until the
configurator-service and user-service are up (and, in dev, until the two caller entries are added: see the box at the top).

**What DevOps must create or rename by hand for this branch** (names, never values):

| What | Where |
| --- | --- |
| Identity `id-configurator-service-<env>`, federated to ServiceAccount `configurator-service`, `Key Vault Secrets User` (the Terraform entry above creates it in QA; by hand or Terraform in dev) | Azure / `workloads.tfvars` |
| The five new secrets of this feature (the table above: `<env>-configurator-service-tokens`, `<env>-configurator-service-user-service-token`, `<env>-workflow-runner-configurator-token`, `<env>-staff-configurator-token`, `<env>-workflow-runner-user-service-token`; `<env>-database-url` is shared), plus the `"workflow-runner"` and `"configurator-service"` entries of `<env>-user-service-tokens` (dev: re-add only after the new user-service image is out; see the box at the top) | Key Vault |
| Env var `WORKER_TEST_UI` -> `WORKER_CONSOLE_API` on the worker (a deployment still setting the old name to `true` refuses to start) | `values-workflow-dev.yaml` |
| New worker settings `USER_SERVICE_URL`, `USER_SERVICE_TOKEN`, `CONFIGURATOR_SERVICE_URL`, `CONFIGURATOR_SERVICE_TOKEN` | `values-workflow-dev.yaml` |
| New bff-internal settings `CONFIGURATOR_SERVICE_URL`, `CONFIGURATOR_SERVICE_TOKEN` | `values-staff-dev.yaml` |
| Ingress path `/wf-runner` -> `/wfr`, and a new `/workflow` path to bff-internal (redeploy the ingress) | chart `internal-ingress.yaml` |
| `onboarding-configurator=values-configurator-dev.yaml` is an entry of `EXTRA_RELEASES` in `environments/dev.conf` (the extras deploy in parallel, so the position is only a convention) | `environments/dev.conf` |

## Database boundary (follow-up, not a deploy step)

**Today there are no per-service database roles.** The workflow-runner, the configurator-service and the rest all
connect with the shared secret `dev-database-url`; no script, job, migration or Terraform file creates a role or a grant.
The runtime-only boundary of the runner is enforced **in code**: the guard tests `tests/test_no_onboard_access.py` and
`tests/test_no_config_access.py` fail if the runner's SQL names `onboard.` or `config.`. **One exception, outside what they
see:** the scheduled job (MPL-1172, `onboard_jobs`) reads `onboard."user"` and writes `onboard.job_run` and
`onboard.inactive_user_report_item` (see "Scheduled jobs on the runner" below).

(`system.wf_runner`, created by migration `WFRUNNER_0001`, is an **application** staff role in `onboard.auth_group` with
the permission `wf_runner.access`. It is not a database role, and no pod uses it to connect.)

Follow-up runbook, to be done by DevOps when the boundary should also hold in the database:
1. Create three database roles (for example `wf_runner`, `configurator`, `user_svc`) and grant: runner `runtime` (read and
   write, plus what its foreign keys reference) **and the `onboard` grants the scheduled job needs** (see below);
   configurator-service `config` (read and write); user-service `onboard`.
2. Create the secrets `dev-workflow-runner-database-url` and `dev-configurator-database-url` (one URL per role; values
   never in the repo) and map them in `values-workflow-dev.yaml` and `values-configurator-dev.yaml` instead of
   `dev-database-url`.
3. Only then revoke the runner's grants on `config` and `onboard` (nothing to revoke before step 1 and 2).

## After the merge: verify v2.2 on dev

Flow v2.2 is `onboarding_v2` **version 4**, released by the Alembic revision `WFR_0005` (single head, after `WFV22_0001`). The
migrate Job loads it because `migration.applyWorkflowReleases` is true (chart default; false only in `values-prod.yaml`) and
an active internal `portal.admin` exists. If none exists, the release records itself and loads nothing (log line
`workflow_release_skipped reason=no_approver retry_from=<revision>`); create an administrator
(`python -m session_login.import_cli`) and run `infra/devops/jobs/workflow-release-retry.yaml` with that `retry_from` value.

1. The migrate Job log has no `workflow_release_skipped` line.
2. Current version (the shared database, a role with read on `config`):

   ```sql
   SELECT v.version_no, v.status, cv.version_no AS current_version_no
   FROM config.workflow w
   JOIN config.workflow_version v ON v.workflow_uid = w.uid
   LEFT JOIN config.workflow_current_version c ON c.workflow_uid = w.uid
   LEFT JOIN config.workflow_version cv ON cv.uid = c.workflow_version_uid
   WHERE w.workflow_key = 'onboarding_v2'
   ORDER BY v.version_no;
   ```

   Expected: version 4 `published` and current. Version 3 is `retired` only if it was published before the release (`WFR_0005` retires it only from `published`); version 2 is `retired` if `WFR_0004` ran as designed.
3. In the Workflow Test Console (WFC): start a case, check that the steps listed are S01-S03, S31-S32, S41-S48, S05 and S06
   (no S04 or S07), and that the first Credit, MDM and GPO team tasks reach the team leads. Cases started before the release keep
   their own version.

**Production:** `WFR_0005` is skipped there (`applyWorkflowReleases: false`), but `WFV22_0001` runs on the next prod
migrate: it adds a CHECK on `onboard.user_group` (the role's type must equal the user's type), the `complete_tasks` action
type, and two external roles (`external.licensing_compliance`, `external.accounts_payable`) that hold no permissions.

**If `WFR_0001`-`WFR_0004` were also skipped for `no_approver` on the same database,** each needs its own retry; `WFR_0005`'s
retry loads only version 4 (its release folder is self-contained).

**A new or changed secret does not reach its pod by itself.** The Secrets Store CSI driver creates the synced Kubernetes secret (`<service>-env`) when a pod first mounts it and never updates it afterwards (rotation is off), and the old pod of a rolling update keeps it alive. The first deploy of this flow therefore crash-looped the runner (`USER_SERVICE_TOKEN is required`), left the staff API without `CONFIGURATOR_SERVICE_TOKEN`, and kept user-service on its old `USER_SERVICE_TOKENS` (the runner got 401). Every deploy rolls every pod (the image tag changes), so the pipeline step *Synced secrets with every key* (`releases.sh <env> refresh-synced-secrets`) deletes each synced secret the releases use before the Helm releases: the new pods create them again from Key Vault's current keys **and values**. A secret changed in Key Vault is therefore live after the next deploy, with nothing to do by hand. Running pods keep what they loaded; a value changed between deploys needs a deploy (or `kubectl -n <namespace> delete secret <service>-env` and a restart).

**If `WFR_0005` logs `workflow_release_skipped reason=draft_not_ours`,** someone already holds a draft numbered 4 in the Configurator. Delete or renumber that draft, then run the retry Job exactly as for `no_approver`, with `RETRY_FROM=WFV22_0001` (the revision `WFR_0005` follows; see the usage lines at the top of `infra/devops/jobs/workflow-release-retry.yaml`). The release never loads into a person's draft.

## QA today

QA has the full stack in code (`environments/qa.conf`): `onboarding-configurator` (`values-configurator-qa.yaml`),
`onboarding-workflow` (`values-workflow-qa.yaml` + `values-workflow-temporal-qa.yaml`), `onboarding-staff` and
`onboarding-rules`, and a Temporal server in namespace `onboard-qa` (`TEMPORAL_*` in `qa.conf`, `values-temporal-server-qa.yaml`).
`values-staff-qa.yaml` routes `/wfr` and `/temporal` and sets `WF_RUNNER_UI`, `WORKFLOW_RUNNER_URL/TOKEN` and
`CONFIGURATOR_SERVICE_URL/TOKEN`. **Do not add these entries again.**

Prepared by hand in QA on 2026-12-21 (the Terraform state account was not reachable from the laptop, so no `terraform apply` ran):

1. Identity `id-configurator-service-qa` (client ID in `values-configurator-qa.yaml`), federated credential
   `bounteous-mack-onboard-qa-configurator-service` and `Key Vault Secrets User` on `kv-mckesson-onboard-qa`, created with `az` under the
   names `workloads.tfvars` gives them. **Before the next `terraform apply` of `30-cluster` for QA, import the three resources**
   (`azurerm_user_assigned_identity`, `azurerm_federated_identity_credential`, `azurerm_role_assignment` of the `configurator-service`
   workload), or the apply fails with "already exists".
2. Key Vault secrets (random values): `qa-configurator-service-tokens`, `qa-configurator-service-user-service-token`,
   `qa-workflow-runner-configurator-token`, `qa-staff-configurator-token`, `qa-workflow-runner-tokens`,
   `qa-workflow-runner-user-service-token`, `qa-staff-workflow-runner-token`.
3. `qa-user-service-tokens` gained `configurator-service` and `workflow-runner` (user-service reads it at start: restart it once).
4. Temporal database: role `temporal`, databases `temporal` and `temporal_visibility`, secret `temporal-db`
   (`jobs/temporal-db-setup.yaml`; QA's PostgreSQL has no Entra admin, so the job signs in with the server login).
5. After the deploy: run the workflow seed job and create the Admin user, as in dev.

**State-changing requests on the staff host (`/workflow`, `/wfr`, `/api`).** These routes are authenticated by the session cookie, which
the browser sends on its own. The protection against a request forged from another site is the `SameSite=Lax` session cookie plus the
Origin check bff-internal runs for every non-public route (`require_same_origin` in `auth_core/session_login/deps.py`, called from
`app/authz_wiring.py`): a POST, PUT, PATCH or DELETE whose `Origin` header is not the staff app's origin is refused with 403
`origin_not_allowed`, before the permission and user-row reads and before the route runs (a request with no valid session gets 401 first, because the session is looked up before the check). A caller that sends no `Origin` (a script, not a browser) is refused the same way.

TODO (not a guard today): add a `guards.yaml` check that `internalIngress.wfRunner` and `WF_RUNNER_UI` are set together;
nothing stops one without the other in a new environment.

## Scheduled jobs on the runner (MPL-1172)

The runner's Temporal worker can keep a Schedule for each scheduled job (`packages/python/mckesson-onboard-jobs/README.md`).
Today there is one: `job-inactive-users` (the users with no sign-in for `INACTIVE_USER_DAYS` days, into `onboard.inactive_user_report_item`).

| Setting                    | dev                                            | QA, stage, prod                              |
| -------------------------- | ---------------------------------------------- | -------------------------------------------- |
| `SCHEDULED_JOBS_ENABLED`   | `"true"` (`values-workflow-temporal-dev.yaml`) | not set: nothing is created and **nothing is sent to Temporal** |
| `INACTIVE_USERS_CRON`      | `"0 2 * * *"` (UTC, five fields; the runner refuses to start otherwise) | not needed |
| `INACTIVE_USER_DAYS`       | `"90"`                                         | not needed                                   |
| `INACTIVE_REPORT_KEEP_DAYS`| not set (default 30)                           | not needed                                   |

- **The migration `JOBS_0001` must be applied first** (the db-migrate job). It creates the two tables.
- **Database grants are NOT verified, in any environment, dev included.** At run time the runner's database login needs
  INSERT and UPDATE on `onboard.job_run`, INSERT and DELETE on `onboard.inactive_user_report_item` and SELECT on
  `onboard."user"`. This page says (above) that all services share the secret `dev-database-url`, which would make this
  work; that has not been checked for the job. Confirm it before switching the job on anywhere. A missing grant shows as a
  failed run (`permission denied`, recorded in `onboard.job_run` when the table can be written) and a failed tick in
  Temporal; nothing else is affected.
- **This is the one place the runner touches `onboard.`** The guard tests below (`test_no_onboard_access.py`) look at
  the runner's own `src`; the job runs from the `onboard_jobs` package, which they do not see. Step 1 of the "Database
  boundary" runbook (runner gets `runtime` grants only) would break the job: give the runner the grants above too, or
  run the job from a service that already has `onboard` access.
- **The flag.** `true` creates the Schedule (and updates it, keeping a pause made in the Temporal UI, each time the worker
  connects). `false`, **set on purpose**, deletes it. **Not set** leaves everything alone, so QA, prod and a developer's
  runner never delete anything (to remove a Schedule: set `false` once and roll out, then unset; from `true` straight to
  unset the Schedule stays and its ticks fail with `JobsOff`). The Schedule id has no environment in it: it relies on the namespace being one per
  environment (`TEMPORAL_NAMESPACE`). Two runners in one namespace with different settings (a rolling deploy that flips the
  flag) can create and delete it in turn for the minutes the rollout takes, and a tick that lands on a runner where jobs are
  off fails with `JobsOff` and no run row. Both end when the rollout ends.
- If the Temporal role cannot delete or create a Schedule, the runner logs `job_schedule_failed` (ERROR) at each connect
  and goes on; cases are not affected.
- **Before rolling the runner back** to an image without the job, pause or delete `job-inactive-users` in the Temporal UI:
  its ticks would start a workflow the old worker cannot run.
