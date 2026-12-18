# Plan: two Helm charts and one values file per environment

Status: proposed, not started. Follow-up to PR #91 (`feature/build-all-images-MPL-1059`), which builds every image and
puts the rule services and QA's staff app into the pipeline.

## Summary

1. **Two charts, one per bundle.** The customer chart and the staff chart are separate, standard Helm charts. Each one
   installs by itself. Shared pieces (the Deployment, Service, Key Vault connection and ingress rule) live once in a
   small library chart that both charts use.
2. **One values file per environment**, `values-<env>.yaml`. It holds the environment's settings, in one section per
   chart, plus a shared `global:` section. Each chart reads its own section. No more per-bundle or per-service files.
3. **Two installs per environment, from the same file:**
   - `onboarding` from the customer chart
   - `onboarding-staff` from the staff chart
4. **Temporal** stays its own release, from the upstream chart. Unchanged.

Why two bundles rather than one: the staff app is likely to move to its own namespace soon. The staff chart is already a
separate install, so the move is an install in a new namespace, and a broken staff app can roll back without touching the
customer app.

## Where PR #91 leaves things

| Environment | Helm releases after #91                                                                                                                           |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| dev         | `onboarding`, `onboarding-staff`, `onboarding-workflow` (with its Temporal overlay), `onboarding-rules`, and `temporal` (not in `EXTRA_RELEASES`) |
| QA          | `onboarding`, `onboarding-staff`, `onboarding-rules`. No worker and no Temporal yet                                                               |

Today there are per-bundle files layered on each other: `values-customer-okta-<env>.yaml`, `values-staff-<env>.yaml`,
`values-customer-parts-off.yaml`, `values-workflow-dev.yaml`, `values-workflow-temporal-dev.yaml`, `values-rules-<env>.yaml`.
The target replaces them with one file per environment.

## The pieces

### 1. The charts

```
charts/
  onboarding-lib/        library chart (type: library): the shared templates, written once
  onboarding-customer/   customer app, user and invitation services, rule services, worker (dev)
  onboarding-staff/      staff app (web and API) and its routes
```

- **`onboarding-lib`** holds the parts both charts need: the Deployment, Service, service account, Key Vault connection
  and ingress rule for a backend, and the same for a web app. It is a library chart, so it is never installed itself.
- **Each chart** has its own `values.yaml` with the defaults for its own services, and its own templates that call the
  library. Each chart reads only its own section of the values file.
- **Each service** has the same fields in its chart's list, with the defaults off:

```yaml
services:
  user-service:
    enabled: false # switched on in values-<env>.yaml
    kind: backend # backend (a container with a port) or web (static files, with routes)
    image: { repository: user-service, tag: "" }
    port: 8003
    readinessPath: /ready
    livenessPath: /health
    workloadIdentityClientId: ""
    config: { LOG_FORMAT: json, SERVICE_NAME: user-service }
    secrets: []
    resources: { requests: { cpu: 50m, memory: 128Mi }, limits: { memory: 384Mi } }
```

### 2. One values file per environment

`values-dev.yaml` and `values-qa.yaml` hold only what differs by environment: hosts, Okta settings, identity IDs, which
services are on, and the secret names. The shared `global:` section is read by both charts. Each chart's section sits
under its own key, so the file can be read top to bottom.

```yaml
global: { environment: qa, registry: acrmckessononboardingqa.azurecr.io, imageTag: "" }
customer:
  ingress: { singleHost: mck-customer.staging-bounteous.com, customerRoutes: true }
  services:
    user-service: { enabled: true, workloadIdentityClientId: fe441a88-... }
    onboard-rules: { enabled: false } # on once its secrets exist
staff:
  internalIngress: { enabled: true, host: mck.staging-bounteous.com }
  services:
    bff-internal: { enabled: true, workloadIdentityClientId: 55583e84-... }
```

The current `values-customer-okta-<env>.yaml` becomes the `customer:` section, and the staff overlay becomes `staff:`.

### 3. The pipeline: one install per chart

`environments/<env>.conf` lists the releases and their charts:

```
RELEASES="onboarding=charts/onboarding-customer onboarding-staff=charts/onboarding-staff"
VALUES_FILE=infra/devops/values/values-dev.yaml
```

For each release the pipeline runs `helm upgrade --install <release> <chart> -f <VALUES_FILE>`. Temporal's steps stay as
they are on dev.

The pipeline reads settings from the environment file with `yq`, as it does today (`bffCustomer.config.OKTA_*`,
`webCustomer.staffAppUrl`, `ingress.singleHost`, `ingress.customerRoutes`, `webInternal.customerAppUrl`,
`webInternal.designDocs`). Those keys move into the `customer:` and `staff:` sections, so `deploy.yml` changes in step
with the charts.

## Rules that stop a bad release

What this layout gives up: a broken service in the customer bundle can roll back the customer app with it. Rules
reduce how often that happens. Some are already enforced by the chart; the rest are to be added.

**Rules the chart already enforces.** A failing rule stops the render, so the deploy never starts:

- a `REPLACE-ME` placeholder left in any values file (`_helpers.tpl`);
- a service switched on without `keyVault.enabled` (`_helpers.tpl`);
- a service switched on without a `workloadIdentityClientId` (`internal-services.yaml`);
- the staff ingress without `webInternal` or `bff-internal` switched on (`_helpers.tpl`).

**Rules to add in the chart:**

- a service switched on must list at least one secret. Today an empty `secrets: []` renders without complaint.

**Rules to add in `prepare`** (the pipeline, before any deploy):

- every secret named by a switched-on service exists in its Key Vault, and the service has an `images.json` entry.
  A render cannot check this, because a render never talks to Key Vault. The pipeline has to ask Key Vault for the
  names, so the deploy identity needs permission to list secrets (open question 4).

**Not covered by any rule:** a secret that is deleted or broken after the check. The pod then waits in
`ContainerCreating`, `--wait` fails, and the release rolls back. `--rollback-on-failure` (Helm 4, already used) puts
the whole release back to the last good revision.

**Keep a service at `enabled: false` until** its identity and secrets exist. The rules above check that; this is the
habit that makes them matter.

Revisit one release per service only for prod, if services start to deploy on different cadences.

## Target

The same in dev and QA:

- **One values file per environment**, `values-<env>.yaml`, with a `customer:` and a `staff:` section.
- **Two installs per environment:** `onboarding` (customer chart) and `onboarding-staff` (staff chart), plus
  `temporal` on dev.
- **Customer chart** holds the customer app, user service, invitation service and the rule services (`onboard-rules`,
  `onboard-mcp`). On dev it also holds the workflow runner. **To confirm:** the worker goes with the customer chart
  rather than the staff chart (open question 3).
- **Staff chart** holds the staff app (`bff-internal`, `web-internal`) and the staff host's routes.
- **No `values-customer-parts-off.yaml`, no `values-rules-<env>.yaml`, no `values-workflow-*.yaml`, no
  `values-staff-<env>.yaml`, and no bundle filter in any template.**
- **Adding a service is two edits:** an entry in `images.json` (Docker builds it), and `enabled: true` in the right
  section of `values-<env>.yaml` (Helm deploys it).
- **The file names change** to `values-<env>.yaml`. The unused `REPLACE-ME` skeletons of the same name are removed first.

## What does not change

- Images: all of `images.json` is built on every run.
- The migration Job, the smoke test, the "images exist for the tag" check, the per-environment web builds, and the
  Temporal database, server and check steps.
- Object names and hostnames. Dev: staff `mck.dev-bounteous.com`, customer `mck-customer.dev-bounteous.com`. QA: staff
  `mck.staging-bounteous.com`, customer `mck-customer.staging-bounteous.com`.

## Order of work

1. **Split the chart, verified by rendering.** Move the shared templates into `onboarding-lib`, then build the customer
   chart and the staff chart from the current chart. Render the current QA and dev files with the current chart, then
   render each new chart with the new file. Each new render must match the matching current release, apart from the
   differences listed in the migration.
2. **QA second**, then **dev**, once QA has run on the new layout for a few days. QA's move is the rule services into
   the customer chart. Dev's move is the worker and the rule services, plus the file change.
3. **Clean-up PR** a week after each, removing the old files.

## Migration (QA, then dev)

The staff release keeps its release name and its objects, so its pods keep running. The commands are a plan, to be
checked in the steps marked **verify**.

1. **Prerequisites.** Every Key Vault secret and workload identity the moved services need must already exist (QA: the
   `qa-onboard-*` secrets; dev: the rules, MCP and worker secrets and identities). A missing secret leaves a pod in
   `ContainerCreating`, and `--wait` then fails. Freeze deploys to the environment until the move is done.
2. **Write the new values file** (`values-<env>.yaml`) and render both charts. **Verify** that the customer render
   matches the union of the live `onboarding` objects and the moved releases (`helm get manifest`), and that the staff
   render matches the live staff objects. Expect differences only in labels, annotations and the pod templates in
   step 3.
3. **Check the labels.** Moved objects get the release name `onboarding` in their `app.kubernetes.io/instance` label.
   Selectors use only `app.kubernetes.io/name`, so no selector breaks. A pod-template label change restarts the moved
   pods (the rules and, on dev, the worker). Do it in a quiet period. The staff pods change only if their labels change
   in the render, which step 2 checks.
4. **Hand the moved objects to `onboarding`.** On every moved object, set the annotation
   `meta.helm.sh/release-name=onboarding` (keep `meta.helm.sh/release-namespace` and the `managed-by: Helm` label).
   This is Helm's documented way to adopt an object. **Verify** on one object in a scratch namespace first.
5. **Upgrade `onboarding`** from the customer chart, same tag, `--wait`. It updates the moved objects in place. The
   migration Job runs before this, as it does today.
6. **Upgrade `onboarding-staff`** from the staff chart, same tag, from the same file. It should change nothing it does
   not already have. **Verify** with `helm diff` or a `helm get manifest` comparison before the run.
7. **Remove the old release records of the moved releases without deleting their objects:**
   `helm uninstall <release> --cascade orphan`. The pinned Helm 4.1.4 supports it. **Verify** that `kubectl get` still
   shows every object, and that `helm list` shows `onboarding`, `onboarding-staff` and (dev) `temporal`.
8. **Smoke test** every host, the worker's `/wf-runner` page (dev), and `kubectl get deploy` for every service.

If step 5 fails: the old release records are still there (step 7 has not run), so the objects are safe, and the fix is a
re-run. If step 7 has run and the new layout is broken: re-create the old releases from the previous commit's chart and
values files at the previous tag with `helm upgrade --install`. Keep those files in git until the move is confirmed.

## Later: the staff app in its own namespace (likely soon)

The charts don't hardcode a namespace; `helm -n` sets it. Because the staff chart is already its own install, the move is
an install in a new namespace. These things change:

- **Service names.** The staff values call customer-side services by short name: `USER_SERVICE_URL: http://user-service:8003`,
  `WORKFLOW_RUNNER_URL` and `TEMPORAL_UI_INTERNAL_URL`. Across namespaces they need full names, such as
  `user-service.<customer-namespace>.svc.cluster.local`.
- **Identities.** Azure ties a workload identity to one namespace and service account. The staff identity
  (`id-bff-internal-<env>`) needs a trust for the new namespace, set up in Terraform.
- **Secrets and certificates.** Key Vault secrets sync into one namespace. The staff namespace needs its own synced
  secrets, and the TLS secret (`onboarding-tls`) must be copied or re-issued there.
- **Pipeline.** `deploy.yml` uses one `NAMESPACE` per environment. The staff release needs its own namespace setting in
  `RELEASES` (for example `onboarding-staff=charts/onboarding-staff@<namespace>`).
- **Network.** There are no NetworkPolicies today. If they are added, allow staff → customer namespace traffic.
- **Cutover.** Objects can't change namespace in place. Install the staff chart in the new namespace, switch the staff
  host over, then remove the old copy. Expect a short staff outage. Once the staff chart is in its own namespace,
  nothing else in the values changes.

## Pipeline and file changes

- **Charts:** create `onboarding-lib`, `onboarding-customer` and `onboarding-staff` from the current chart (see Order of
  work, step 1). Keep the `workflow-runner` default block in the customer chart's list.
- **Chart guard:** a switched-on service lists at least one secret (`internal-services.yaml`, in the library chart).
- **`prepare` pre-check:** a switched-on service must have an `images.json` entry, and each of its secrets must exist in
  Key Vault. Fails the run before anything is deployed.
- **`environments/<env>.conf`:** `RELEASES` replaces `EXTRA_RELEASES`. `VALUES_FILE` points at `values-<env>.yaml`.
- **`deploy.yml` and `releases.sh`:** install each release from its chart, using the same file. Keep the Temporal steps on
  dev. The `yq` reads move to the `customer:` and `staff:` sections.
- **`ci.yml`:** render both charts for every environment.
- **Clean-up PR, a week after each environment:** delete the per-bundle files (`values-customer-okta-<env>.yaml`,
  `values-staff-<env>.yaml`, `values-customer-parts-off.yaml`, `values-rules-<env>.yaml`, `values-workflow-dev.yaml`,
  `values-workflow-temporal-dev.yaml`).
- **Docs:** update `build-deploy-pipeline.md` ("Several releases per environment"), `workflow-runner-environments.md` and
  `internal-services-dev.md`.

## Open questions to settle before starting

1. **Helm 4 and adoption.** Confirm on a scratch namespace that annotation-based adoption works with Helm 4's
   server-side apply (field managers can make an upgrade refuse to change an object another manager set).
2. **Pod restart.** Confirm the moved pods come back cleanly after the label change in step 3.
3. **Worker placement.** Confirm the worker goes into the customer chart on dev.
4. **Pre-check permission.** The pre-check needs the deploy identity to list secret names in each Key Vault. Check what
   `infra/terraform/modules/github-deploy-identity` grants today. If it grants none, add a read-only role on the vaults
   in Terraform, as a separate change before the pre-check.
5. **Temporal for QA.** Out of scope here. It needs the worker, its secrets and the "TODO before QA" in
   `temporal-operations.md`, and it is its own piece of work.
6. **Timing.** Pick a window per environment, agree who is on call, and say in the team channel that deploys are frozen.
7. **Staff namespace.** Choose the namespace name and the date, and do the Terraform trust and secret work for it
   before the cutover.
8. **Library chart versions.** Decide how the two charts pin `onboarding-lib` (a version number, or a local path in the
   same repo). A local path is simpler while both live in this repo.

## Done when

- `helm list -n bounteous-mack-onboard-dev` shows `onboarding`, `onboarding-staff` and `temporal`;
  `helm list -n bounteous-mack-onboard-qa` shows `onboarding` and `onboarding-staff`.
- Every object from the moved releases is still there, owned by `onboarding`.
- Smoke tests pass on every host; on dev an Admin runs a workflow end to end from the staff app.
- Dev and QA have the same shape: one values file, two charts, one install per chart, no per-bundle files.
- Adding a service takes an `images.json` entry and an `enabled: true` in `values-<env>.yaml`.
