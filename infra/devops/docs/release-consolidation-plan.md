# Plan: one Helm release per environment

Status: proposed, not started. Follow-up to the image-build change (`feature/build-all-images-MPL-1059`), which
deliberately leaves the release layout alone.

## Problem

Each environment runs its Helm releases as a set of overlays. On dev there are three releases in one namespace,
upgraded one after another by the same pipeline run at the same tag:

| Release | Values | Runs on dev |
| --- | --- | --- |
| `onboarding` | `values-customer-okta-dev.yaml` | `web-customer`, `bff-customer`, `user-service`, `invitation-service`, `db-migrate` Job |
| `onboarding-staff` | customer values, `values-staff-dev.yaml`, `values-customer-parts-off.yaml` | `bff-internal`, `web-internal`, the staff ingress |
| `onboarding-workflow` | `values-workflow-dev.yaml` (standalone) | `workflow-runner` |

QA has only `onboarding`. A fourth release, `onboarding-rules` (`values-rules-dev.yaml`, standalone), is written but
not deployed.

The split costs more than it returns:

- **Helm cannot share an object between releases.** Object names are fixed by the chart (`bff-internal`,
  `web-internal`, the ingresses; the release name is not in them), so two releases in one namespace must be kept
  apart by hand. `values-customer-parts-off.yaml` does that for the staff release, and its header warns that the
  wrong layering would remove the customer app. This is the fragile part.
- **Nothing rolls the releases separately.** The pipeline deploys all of them in one run at one tag, and a failure
  in an extra release is handled by re-running the whole deploy.
- **QA would need the same structure built out** to get the staff app or the worker, copying the layering.

## Target

- **One release per environment**, named `onboarding`, from one values file per environment. Services are switched
  on with `services.<name>.enabled` and `webInternal.enabled` / `internalIngress.enabled`, which the chart already
  supports.
- **`environments/<env>.conf` has no `EXTRA_RELEASES`.** `releases.sh deploy-extra` and its deploy step are removed.
- **Rules and MCP** (`onboard-rules`, `onboard-mcp`) join the same file when their identities exist, not as a fourth
  release.
- **QA** gets the staff app and the worker by switching their values on, once their identities, secrets and
  hostname exist. No new structure.

## What does not change

- Images: all of `images.json` is built on every run (`feature/build-all-images-MPL-1059`).
- The migration Job, the smoke test, the "images exist for the tag" check, and the per-environment builds.
- Object names and hostnames. The staff app keeps `mck.dev-bounteous.com` and the customer app keeps
  `mck-customer.dev-bounteous.com`.

## Migration on dev (the risky part)

The live dev cluster has staff pods and the worker running. A careless move (a delete, a new release that cannot
adopt the objects) takes them down. The steps below keep the pods running; the commands are a plan, to be checked
in the steps marked **verify**.

1. **Prerequisites.** Every Key Vault secret and workload identity the combined file needs must already exist: the
   staff and worker secrets, `id-bff-internal-dev`, `id-workflow-runner-dev`. A missing secret leaves a pod in
   `ContainerCreating`, and `--wait` then fails the whole combined release (the staff overlay's header describes
   this). Freeze deploys to dev until the cutover is done.
2. **Build the combined values file** (for example `values-dev-single.yaml`): the customer values, then the staff
   overlay, then the worker's values, with the parts-off file no longer needed. Check the keys do not collide
   (`services.*`, `ingress`, `keyVault`). **Verify** by rendering it and diffing the result against the union of the
   live manifests (`helm get manifest onboarding`, `onboarding-staff`, `onboarding-workflow`). Expect differences
   only in labels and annotations, and in pod templates whose labels change (see below). Anything else is a bug.
3. **Check the labels.** The chart's `app.kubernetes.io/instance` label is the release name, so moving objects to
   `onboarding` changes it on each object. Selectors use only `app.kubernetes.io/name` (the helper says so), so no
   selector breaks. But a pod-template label change triggers a rolling restart of the staff pods. Expect that, and
   do it in a quiet period.
4. **Hand the objects to the new release.** For each object of `onboarding-staff` and `onboarding-workflow`, set the
   annotations `meta.helm.sh/release-name=onboarding` (and keep `meta.helm.sh/release-namespace`). This is Helm's
   documented way to adopt an object. **Verify** on one object in a scratch namespace first.
5. **Upgrade the main release** with the combined file, same tag, `--wait`. The objects it now owns are updated in
   place. The migration Job runs as before, before this step.
6. **Remove the old release records without deleting the objects:**
   `helm uninstall onboarding-staff --cascade orphan` and the same for `onboarding-workflow`. The pinned Helm 4.1.4
   supports `--cascade orphan`. **Verify** that `kubectl get` still shows every object afterwards, and that
   `helm list` shows only `onboarding`.
7. **Smoke test** both hosts, and the worker's `/wf-runner` page, as the deploy's smoke test does.

If step 5 fails: the old records are still there (step 6 has not run), so the staff and worker objects are still
safe, and the fix is a re-run. If step 6 has run and the combined release is broken: re-create the old releases from
their values files at the previous tag with `helm upgrade --install` (the staff release's values stay in git until the
cutover is confirmed; do not delete them before then).

## Pipeline changes (after the cutover)

- `environments/dev.conf`: drop `EXTRA_RELEASES`, point `VALUES_FILE` at the combined file.
- `deploy.yml`: remove the "Helm releases (extra)" step. The "Every release renders" check keeps working with one
  release.
- `releases.sh`: keep `render` and `services`; `deploy-extra` goes.
- `ci.yml` "helm releases render": render the combined file.
- Remove the parts-off file and the old overlays, in a separate PR after a week on the combined release.
- Update `build-deploy-pipeline.md` ("Several releases per environment").

## Open questions to settle before starting

1. **Helm 4 and adoption.** Confirm on a scratch namespace that annotation-based adoption works with Helm 4's
   server-side apply (field managers can make an upgrade refuse to change an object another manager set).
2. **Pod restart.** Confirm the staff and worker pods come back cleanly after the label change in step 3.
3. **Worker's Key Vault settings.** Confirm the worker's `keyVault` block can sit beside the customer's (its SPC is
   per service through `internal-services.yaml`, so it should).
4. **Rules and MCP.** Their file is standalone too, so the same move applies once their identities exist. Decide
   whether they join the dev cutover or come after it.
5. **Timing.** Pick a window; agree who is on call; and say in the team channel that dev deploys are frozen.

## Done when

- `helm list -n bounteous-mack-onboard-dev` shows one release, `onboarding`.
- Every object from the three old releases is still there, owned by `onboarding`.
- The smoke test passes on both hosts; an Admin runs a workflow end to end from the staff app.
- The QA values file is the same shape as dev's, so enabling the staff app there is a values change.
