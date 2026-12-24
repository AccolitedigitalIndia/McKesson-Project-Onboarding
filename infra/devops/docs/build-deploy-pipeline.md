# CI and deploy pipeline

GitHub Actions checks every change and deploys it to AKS. Environments are described by data
(`infra/devops/environments/<env>.conf`), not by copies of the pipeline.

| Workflow | When | Does |
| --- | --- | --- |
| [`ci.yml`](../../../.github/workflows/ci.yml) | every pull request into `dev`, `main` or `qa-release`; called by `dev-pipeline.yml` | `pnpm verify`: lint, typecheck, tests, migration tests, JS and Python builds |
| [`dev-pipeline.yml`](../../../.github/workflows/dev-pipeline.yml) | every push to `dev` that comes from a merged pull request (not docs-only or Terraform-only; a direct push starts nothing, see its `gate` job) | runs `ci.yml`, then, if it passes, `deploy.yml` for **dev** |
| [`qa-pipeline.yml`](../../../.github/workflows/qa-pipeline.yml) | every push to `qa-release` (a merged pull request from `dev`) | `deploy.yml` for **qa** with rollback on failure, then posts the result |
| [`deploy.yml`](../../../.github/workflows/deploy.yml) | called by `dev-pipeline.yml` and `qa-pipeline.yml`, or run by hand for **dev only** (Actions tab, "Run workflow"; `qa` is not offered: QA deploys only from a merged pull request into `qa-release`) | builds the images and deploys one environment |
| [`terraform-plan.yml`](../../../.github/workflows/terraform-plan.yml) | pull requests touching `infra/terraform` | fmt, validate, test, tflint, plan (Terraform applies run from a laptop) |

## Which branch deploys where

| Environment | Deployed | From | Status |
| --- | --- | --- | --- |
| dev | automatically when a pull request is merged into `dev`, after CI passes (not on a direct push) | `dev` | wired, needs the one-time setup |
| qa | automatically on every push to `qa-release`, i.e. when a pull request from `dev` is merged | `qa-release` | wired, needs the one-time setup (the `qa-release` branch, its protection, the federated credential) |
| stage | on purpose, after a reviewed PR from `dev` into `main` | `main` | not built yet (see "Adding stage or prod") |
| prod | the same | `main` | not built yet |

## QA: promote dev to qa

QA holds the build somebody chose to promote, and no step after the merge is manual:

1. Open a pull request **from `dev` into `qa-release`** (`gh pr create --base qa-release --head dev`). CI (`pnpm verify`) runs on it.
2. Merge it with **Create a merge commit** (not squash), so `qa-release` holds the same files as `dev`.
3. `qa-pipeline.yml` runs: it builds the images from the `qa-release` commit, pushes them to QA's registry and runs `deploy.yml`
   for `qa` (migrate, synced secrets, Helm releases, smoke test, rollout check) with `rollback_on_failure`.
4. **Post-deploy check** (`releases.sh qa post-check`, the `post-deploy-check` skill automated): every deployment rolled
   out, no pod crash-looping or failing to pull, every synced secret has every key, no `IdentityUnavailable` that lasts,
   and a workflow release that loaded nothing is reported as a warning.
5. If the deploy or the check fails, every Helm release goes back to the revision it had before the run
   (`releases.sh qa rollback`; the run stays red). **Database migrations are not undone**, so a migration must stay
   compatible with the previous release's code.
6. The result (deployed, failed and rolled back, rollback failed) is posted to the channel behind the repository secret
   `QA_NOTIFY_WEBHOOK` (an incoming webhook taking `{"text": "..."}`, Slack or Teams); without it the result is only
   in the run summary.

To redeploy a tag already in QA's registry, run `deploy` by hand on branch `qa-release` with `image_tag` set. A QA deploy from
any other branch is refused (`ALLOWED_REF`).

The branch is `qa-release`, not `qa`: Git cannot hold `qa` next to the existing `qa/test-automation`.

One-time setup for this: create the `qa-release` branch from `dev`; protect it (pull request required, check `pnpm verify`,
no direct push, no force push, same as `dev`); apply `infra/terraform/envs/qa` layer `30-cluster` so the federated
credential of `id-github-deploy-qa` trusts `refs/heads/qa-release` instead of `refs/heads/dev`; set the repository secret
`QA_NOTIFY_WEBHOOK`.

## What `deploy.yml` does

1. **prepare**: reads `environments/<env>.conf`, works out the tag (short commit SHA), the images to build and the
   images this environment runs.
   - **Built**: every image in [`environments/images.json`](../environments/images.json), on every run (ten
     today), whether or not the environment runs it. A new service is added to `images.json` once; whether an
     environment runs it is decided by its Helm values alone.
   - **Run**: `web-customer`, `bff-customer` and `db-migrate` always; any other service only where one of the
     environment's releases has `services.<name>.enabled: true`, and `web-internal` where one has
     `webInternal.enabled: true` (see "Several releases per environment"). Today dev runs all ten and QA nine (no
     worker). Only these are checked
     to exist at the tag before the release, so redeploying an older tag works even if it predates a newer image.
2. **build**: every image in parallel, pushed to the environment's registry with that tag. The web image's
   `VITE_OKTA_ISSUER`, `VITE_OKTA_CLIENT_ID` and `VITE_SIGNIN_TRANSPORT` come from `bffCustomer.config` in the
   environment's values file, so the browser and the API cannot disagree. `web-internal` is built with the customer
   app's URL baked in (`https://<ingress.singleHost>`, or `webInternal.customerAppUrl` when `ingress.customerRoutes`
   is false); where the environment does not run the staff app and gives no such URL, a placeholder is used, and
   where it does run it, a missing URL fails the build. The images are built per environment, not promoted: the web
   images have the environment's Okta app and URLs baked in.
3. **deploy**: check every image the environment runs exists for the tag, run the `db-migrate` Job, `helm upgrade --install onboarding ...
   --set global.registry=... --set-string global.imageTag=<tag> --wait`, optionally seed, then `GET /api/health` and `/`
   through the public ingress. With Key Vault the Secret `bff-customer-env` is created by the API pod, so on a first
   install the migration runs after the release instead. That works because no readiness probe needs the schema
   (bff-customer's `/health` does not touch the database, user-service's `/ready` is `SELECT 1`, invitation-service
   waits for user-service), so the release becomes ready before the migration; keep it that way, or a first install
   cannot complete. The post-release migration runs even if the release step failed. One deploy per environment runs at a time; a push-triggered
   deploy whose commit is no longer the tip of `dev` when its turn comes is skipped (the newer push's run deploys), so
   a slow build of an older commit never overwrites a newer one.

**Temporal is not built here.** The server is installed from the upstream `temporal/temporal` Helm chart (pinned in
`TEMPORAL_CHART_VERSION`), so it has no entry in `images.json`, is not in the "built" or "run" lists above, and is
not part of the "images exist" check. In an environment whose `.conf` sets `TEMPORAL_VALUES` (dev today), `deploy.yml`
runs three more steps after the extra releases: `scripts/temporal-db.sh`, `releases.sh <env> temporal-deploy` and
`releases.sh <env> temporal-check`. QA has none, so they do nothing there. See
[temporal-operations.md](temporal-operations.md).

The release passes no per-component tags, so the first run for an environment replaces any set by hand (QA currently
runs `web-customer:okta-9693938`). The Jobs run through [`scripts/run-job.sh`](../scripts/run-job.sh), which also
works from a laptop. `link-user` stays manual: it takes a person's email, which is never passed through CI.

### Several releases per environment

An environment can run more than one Helm release in the same namespace. `environments/<env>.conf` lists the extra
ones in `EXTRA_RELEASES` (`<release>=<values file>[,<values file>...]`, files in `infra/devops/values/`, layered in
order like `helm -f a -f b`). Dev has three: `onboarding-staff` (bff-internal and web-internal: the customer values,
the staff overlay, then `values-customer-parts-off.yaml`, so the two releases never own the same object),
`onboarding-workflow` (the worker: `values-workflow-dev.yaml`, then its Temporal overlay) and `onboarding-rules`
(onboard-rules and onboard-mcp, `values-rules-dev.yaml` on its own). QA has the same minus the worker:
`onboarding-staff` (`values-staff-qa.yaml`, layered the same way) and `onboarding-rules` (`values-rules-qa.yaml`).
QA's staff app was first deployed by hand inside `onboarding`; the first pipeline run with `onboarding-staff` removes
it from `onboarding` and creates it again in its own release (the staff app is down while its new pods start). The
Temporal server is a release of its own too (`temporal`, from the upstream chart), but it is not in `EXTRA_RELEASES`: see the Temporal note above.

[`scripts/releases.sh`](../scripts/releases.sh) does the work for both workflows: `render` (every release, no
cluster), `services` (which services any release enables, so which images the environment runs) and `deploy-extra`.
A deploy now:

1. builds **every** image at the tag (all of `images.json`, not only the ones these releases run);
2. checks that **every release renders** before anything changes (CI runs the same check on every pull request);
3. migrates, then upgrades the main release as before;
4. upgrades the extra releases at the same tag, all at once (`releases.sh deploy-extra` starts them together and fails
   the step if any failed). A failure here leaves the customer app already updated, so read the step's log, fix, and
   run the deploy again.

A manual `image_tag` run needs every release's images to exist at that tag (the "Images exist" step says which are
missing); to go back further than the extra releases' images, use `helm rollback` on the main release only.

`onboarding-rules` was installed by hand on 2026-12-15 with the same values; listing it in `EXTRA_RELEASES` makes the
pipeline upgrade that release in place. Its identities and Key Vault secrets are in the header of
`values-rules-dev.yaml`.

Manual inputs: `image_tag` (deploy an existing tag without building; a full SHA is accepted and cut to the 7 characters
the images are tagged with), `migrate` (untick it to roll back to an older build, whose `alembic upgrade head` does
not know the database's newer revision), `seed_customers`.

An `image_tag` run deploys the old images with the chart and values of the commit the run is started from, not the
ones they were released with. To undo a release exactly (images, chart and values together), use
`helm -n <namespace> rollback onboarding [revision]`. Tags are short SHAs and a rebuild of the same commit pushes the
same tag again, so nothing is pinned by image digest.

## CI

`ci.yml` installs Node 22 + pnpm, Python 3.11 + Poetry (the version that wrote the lock files) and ruff, runs
`pnpm install --frozen-lockfile` and `pnpm winit:python`, then `pnpm verify`, the repository's own full gate. A
throwaway PostgreSQL 17 is started as a service and exposed as `TEST_DATABASE_URL`, so the migration and repository
tests run instead of skipping. Needs no Azure access, so it works before any of the setup below.

Not covered: Terraform (`terraform-plan.yml`), the contract drift check (`scripts/codegen`, a pre-commit hook), and
the images (a broken Dockerfile shows at the build step of a deploy). The first runs may need small fixes: this was
written without being able to run Python locally.

## Why each environment trusts only one branch

GitHub Environments are not available on this repository, so there is no approval step and no environment-scoped
identity. Instead, each environment has its own Azure identity whose federated credential trusts one git ref:

| Environment | Subject the identity trusts |
| --- | --- |
| dev | `repo:AccolitedigitalIndia@135004120/McKesson-Project-Onboarding@1463765083:ref:refs/heads/dev` |
| qa | `repo:AccolitedigitalIndia@135004120/McKesson-Project-Onboarding@1463765083:ref:refs/heads/qa-release` |
| stage, prod (later) | `repo:AccolitedigitalIndia@135004120/McKesson-Project-Onboarding@1463765083:ref:refs/heads/main` |

The repository uses GitHub's immutable subjects (the owner's and repository's numeric ids after `@`), and Entra ID
matches the subject exactly, so the Terraform setting `github_deploy.repository` carries the ids too.

Pull requests (`...:pull_request`) and other branches get no Azure token, even if they edit a workflow, and
`ALLOWED_REF` in the `.conf` file turns that into a clear error. So **whoever can merge to `dev` can deploy dev, and
whoever can merge to `qa-release` can deploy QA**; for prod, who can merge to `main`.

A manual `deploy` run does not run CI first, so it can deploy a commit whose CI failed, and any workflow file on `dev`
that asks for `id-token: write` can sign in as the identity. **Branch protection on `dev` is therefore a prerequisite
for turning any deploy on**: required review and the required check `pnpm verify` keep unreviewed or red commits off
the branch (section 4 below, and [pr-quality-gates.md](pr-quality-gates.md)). Protect `main` the same way before
stage or prod exists. `.github/CODEOWNERS` is a commented template, so `.github/` and `infra/` have no enforced
reviewer until its owners are filled in.

## One-time setup (not done yet)

Per environment, in this order. Nothing here is a secret. QA and dev are independent: either can wait.

### 1. Azure: the deploy identity (Terraform)

`layers/30-cluster` creates `id-github-deploy-<env>` with its federated credential and its three roles
([modules/github-deploy-identity](../../terraform/modules/github-deploy-identity/README.md)), from `github_deploy` in
`infra/terraform/envs/<env>/cluster.tfvars`:

| Role | Scope | For |
| --- | --- | --- |
| Container Registry Repository Writer | the environment's registry | push images, check they exist |
| Azure Kubernetes Service Cluster User Role | the environment's cluster | fetch a kubeconfig |
| Azure Kubernetes Service RBAC Admin | the environment's namespace only | the Helm release and Jobs |

```bash
cd infra/terraform
bash scripts/run-layer.sh qa 30-cluster plan     # expect: 1 identity, 1 federated credential, 3 role assignments, to add
bash scripts/run-layer.sh qa 30-cluster apply
terraform -chdir=layers/30-cluster output github_deploy_variables
```

The plan must show only those 5 additions; anything else in it is drift to look at before applying. Whoever applies
needs to be allowed to create role assignments on the registry and cluster (the same rights the layer's other role
assignments already need).

**Dev** gets its identity with the rebuilt cluster (`aks-mckesson-onboarding-dev-01`): dev's `30-cluster` has not been
applied yet. Until the rebuild, keep `DEPLOY_DEV_ENABLED` unset: every merged pull request into `dev` then runs CI only. Deploying the
*current* dev cluster from CI would need a hand-made identity (`az identity create`, `az identity federated-credential
create` and the three roles above on the current cluster; give it another name, such as `id-github-deploy-dev-interim`,
so it does not collide with Terraform's) and these checks first, because that cluster and registry predate the
Terraform conventions:

```bash
az aks show -g rg-mckesson-onboarding-account-dev -n aks-mckesson-onboarding-dev \
  --query "{azureRbac:aadProfile.enableAzureRbac, localAccountsDisabled:disableLocalAccounts}"   # azureRbac must be true
az acr show -n acrmckessononboarardingdev --query roleAssignmentMode                            # Abac... or legacy
```

Dev's own setup doc ([internal-services-dev.md](internal-services-dev.md)) pushes with `AcrPush`, so the registry is
probably still in legacy mode: then the interim identity needs `AcrPush` instead of Container Registry Repository Writer
(Writer does nothing in legacy mode). Terraform's registry module sets ABAC mode, so applying dev's `10-foundation`
switches it, and from then on only the Repository roles count: re-grant whoever pushes by hand (or use the pipeline).

At the cutover, set `CLUSTER` in `environments/dev.conf` to the new name. If the dev release's objects were created
with `kubectl apply` rather than Helm, the first deploy fails with an ownership error until they are adopted (README,
"Before the first deploy to the existing dev cluster"). The smoke test reaches `mck.dev-bounteous.com` from
GitHub's runners, so that host must be open to the internet.

If the federated credential's subject is not exactly what GitHub sends, sign-in fails with `AADSTS700213` or
`AADSTS70021`. Compare it with `sub_claim_prefix` from
`gh api repos/AccolitedigitalIndia/McKesson-Project-Onboarding/actions/oidc/customization/sub`.

### 2. GitHub: repository variables

Repository **Settings > Secrets and variables > Actions > Variables tab > New repository variable** (needs the
repository's admin role). Variables, not secrets: these are IDs, and variables show in logs, which helps debugging.

| Variable | Value |
| --- | --- |
| `AZURE_TENANT_ID` | from `github_deploy_variables` (shared by all environments and `terraform-plan.yml`) |
| `AZURE_SUBSCRIPTION_ID_<ENV>` | from `github_deploy_variables` |
| `DEPLOY_CLIENT_ID_<ENV>` | from `github_deploy_variables` |
| `DEPLOY_<ENV>_ENABLED` | `true`, **last**: until then that environment's deploys skip. **Dev: not before the cluster rebuild cutover** (dev's identity has rights only on `aks-mckesson-onboarding-dev-01`, while `dev.conf` still names the current cluster, so every push to `dev` would fail with a 403) |

### 3. First run

Merge a pull request from `dev` into `qa-release` (the QA deploy cannot be run by hand: `deploy.yml` offers only `dev` as a manual target). Watch the three jobs;
the run summary lists the images and the Helm history. Then QA runs the head of `dev` with the pipeline's tags.

### 4. Branch protection (GitHub)

See "Why each environment trusts only one branch" above: the branch is the gate, so it is only as strong as the
branch's protection. Repository **Settings > Rules > Rulesets > New ruleset > New branch ruleset** (or **Settings >
Branches > Add classic branch protection rule**), admin role needed:

- target `dev`: require a pull request before merging, require status checks to pass with **pnpm verify** (it can be
  picked once CI has run at least once), block force pushes, restrict deletions;
- target `main` (before stage or prod exists): the same, plus at least one approval.

On a **private repository on GitHub's Free plan**, rulesets and branch protection are not enforced (the page says so,
with an upgrade prompt). This repository is private; if that message appears, the protection above needs GitHub Team
or higher, and until then anyone with write access can push to `dev` directly; that no longer deploys dev (the `gate` job skips it), but it bypasses review and CI, and a direct push is deployed only by running `deploy` by hand.

## Adding stage or prod

1. Values file for it (the skeletons `values-dev.yaml` and `values-prod.yaml` are the starting shape), registry,
   cluster and namespace (Terraform: add `envs/<env>`).
2. `infra/devops/environments/<env>.conf` (copy `qa.conf`) with `ALLOWED_REF=refs/heads/main`, and its suffix.
3. `github_deploy` in its `envs/<env>/cluster.tfvars` with `refs = ["refs/heads/main"]` (apply `30-cluster`), and
   the GitHub variables with the new suffix.
4. Add the environment to the `options` of `deploy.yml`'s manual trigger, protect `main`, and (for stage) a workflow
   like `dev-pipeline.yml` that runs on push to `main`. Prod stays a manual run.

## When a run fails

- **Helm release failed**: the old pod keeps serving (one replica, rolling update). The step "Cluster state (on
  failure)" prints pods and events. Fix and push, or roll back: `helm -n <namespace> rollback onboarding` (exact:
  the previous release's images, chart and values), or run `deploy` with an older `image_tag` and `migrate` unticked
  (old images, current chart and values). Either way the database stays on the newer schema, so this only works while
  migrations are backward compatible.
- **`another operation (install/upgrade/rollback) is in progress`**: a run was cancelled half-way through a
  release. `helm -n <namespace> history onboarding`, then `helm rollback` to the last deployed revision.
- **Migration failed**: the release did not run, so the old version is still live against the unchanged schema
  (a failed Alembic migration is rolled back in its transaction). The Job and its logs stay in the namespace.
- **Run skipped with "the repository variable DEPLOY_<ENV>_ENABLED is not 'true'"**: the setup above is not finished.
- **`<env> deploys run from refs/heads/... only`**: run it from the branch named in `environments/<env>.conf`.
- **`AADSTS700024` (client assertion not within its valid time range)**: the GitHub token behind the Azure session
  is short-lived. Each job signs in right before it first needs Azure; keep it that way when adding steps.
- **Two pushes to `dev` close together**: deploys of one environment run one at a time; a deploy still waiting when a
  newer one arrives is replaced by it, so the newest commit always wins.

## Later

- The actions are pinned to commit SHAs and `kubelogin` and Helm to versions: bump them on purpose.
- Cache Poetry's downloads in CI if it gets slow.
- A real certificate for QA, then set `SMOKE_INSECURE=false` in `environments/qa.conf`.
