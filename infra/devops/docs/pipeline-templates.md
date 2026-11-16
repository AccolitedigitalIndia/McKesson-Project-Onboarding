# Pipeline templates

`bitbucket-pipelines.yml` defines reusable step templates under `definitions: steps:` and assembles them under
`pipelines:`. Templates take no parameters. A template behaves differently per environment because the step that
uses it declares `deployment:` (which selects that Bitbucket Deployment's variables) and `runs-on:` (which selects
the runner). Reuse a template by merging it:

```yaml
- step:
    <<: *build-and-dry-run
    name: Build, push and Helm dry run (mckesson-onboarding-dev)
    deployment: test
    runs-on: [self.hosted, linux.shell, mckesson.nonprod]
```

## Pipelines

> **Currently only the manual `custom:` pipelines are active.** The automatic triggers (pull requests, `develop`,
> `main`) are commented out in `bitbucket-pipelines.yml`; the table shows what they run once re-enabled.

| Pipeline                     | Trigger                       | Steps                                                                                   |
| ---------------------------- | ----------------------------- | --------------------------------------------------------------------------------------- |
| `pull-requests` `**`         | every PR                      | `validate-branch`, then in parallel: lint-typecheck, build, pre-commit, test, helm-lint |
| `branches: develop`          | push                          | checks only (QA deploy block is commented out, shape included)                          |
| `branches: main`             | push                          | checks only (prod deploy block with manual approval is commented out, shape included)   |
| `custom: deploy-dev`         | manual, any branch            | ONE step, `build-and-dry-run` on the dev environment (**no deploy yet**)                |
| `custom: supabase-keepalive` | scheduled in the Bitbucket UI | unchanged from the previous pipeline                                                    |

## Templates

| Template                                        | Runs on                           | Purpose                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| ----------------------------------------------- | --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `validate-branch`                               | Bitbucket cloud                   | Branch name must be `feature/*`, `bugfix/*`, `hotfix/*` (or `develop` for release PRs). Merge paths: feature/bugfix to `develop`, hotfix to `main`, `develop` to `main`. While no `develop` branch exists on the remote, feature/bugfix into `main` is allowed with a warning.                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `lint-typecheck`, `build`, `pre-commit`, `test` | Bitbucket cloud                   | Unchanged from the previous pipeline.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `helm-lint`                                     | Bitbucket cloud                   | Downloads Helm (pinned v3.17.3, checksum verified), lints and renders the chart with every `values-*.yaml`, then asserts the guard rails still reject unsafe input, skeleton files that still contain `REPLACE-ME`, and mock auth in prod.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `build-and-dry-run`                             | hosted runner (self-hosted later) | One step (a deployment environment may appear only once per pipeline run, and deployment variables exist only in a step that declares `deployment:`). Checks the variables first, installs missing tools (Azure CLI 2.85.0, `kubectl`/`kubelogin`, Helm 3.17.3, Trivy v0.58.1), signs in (mode from `AZURE_AUTH_MODE`), builds `bff-customer` and `web-customer` tagged with the short commit SHA, fails on fixable HIGH/CRITICAL findings (Trivy), pushes to ACR, gets cluster credentials and runs `helm upgrade --install --dry-run=server --hide-secret`. **The only Helm call in use is the dry run.** The real deploy (atomic upgrade, smoke test through `kubectl port-forward`, rollback) is kept as commented lines at the end of the script. |

## Deployment variables

Set per environment under Repository settings > Deployments. Names are identical in every environment; only values differ.

| Variable                                  | Used by                | Example                                               |
| ----------------------------------------- | ---------------------- | ----------------------------------------------------- |
| `AZURE_AUTH_MODE` (required)              | build-and-dry-run      | `secret`, `oidc` or `identity` (see below)            |
| `AZURE_TENANT_ID`                         | modes `secret`, `oidc` | Entra tenant of the target subscription               |
| `AZURE_CLIENT_SECRET` (**Secured**)       | mode `secret`          | service principal secret; temporary, rotate regularly |
| `AZURE_CLIENT_ID`                         | build-and-dry-run      | app registration or managed identity client ID        |
| `AZURE_SUBSCRIPTION_ID`                   | both                   | subscription of the target environment                |
| `RESOURCE_GROUP`                          | build-and-dry-run      | `rg-mckesson-onboarding-account-dev`                  |
| `AKS_NAME`                                | build-and-dry-run      | `aks-mckesson-onboarding-dev`                         |
| `ACR_NAME` / `ACR_LOGIN_SERVER`           | build-and-dry-run      | registry name and `<name>.azurecr.io`                 |
| `NAMESPACE`                               | build-and-dry-run      | namespace to deploy into                              |
| `VALUES_FILE`                             | build-and-dry-run      | `values-internal-dev.yaml`                            |
| `RELEASE_NAME`                            | build-and-dry-run      | optional, default `onboarding`                        |
| `VITE_API_BASE_URL`, `VITE_AUTH_PROVIDER` | build-and-dry-run      | compiled into the web image                           |
| `VITE_OKTA_ISSUER`, `VITE_OKTA_CLIENT_ID` | build-and-dry-run      | optional unless the provider is `okta`                |

Everything above is non-secret except `AZURE_CLIENT_SECRET`, which must be a **Secured** Deployment variable and exists
only in mode `secret`.

### Azure sign-in modes (`AZURE_AUTH_MODE`)

| Mode       | Use when                                                  | Needs                                                                                                                                             |
| ---------- | --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `secret`   | Hosted runner, simplest start (temporary)                 | An Entra app registration with a client secret and the roles below                                                                                |
| `oidc`     | Hosted runner, no stored secret                           | A federated credential trusting Bitbucket's OIDC issuer. Verify that Entra can match Bitbucket's per-step token subject; it changes on every run. |
| `identity` | Self-hosted runner with a managed identity (target state) | A managed identity on the runner VM; no secret                                                                                                    |

The identity (whichever mode) needs: AcrPush on the registry; AKS cluster user role and an RBAC writer role scoped to
the target namespace. Use a separate identity for prod.

## Runners

**Now: Bitbucket's default hosted runner.** The steps use the image `nikolaik/python-nodejs:python3.11-nodejs20` and install
what they need at start: Azure CLI (pinned 2.85.0), `kubectl` and `kubelogin` (via `az aks install-cli`, latest, not
pinned yet), Helm (pinned 3.17.3, checksum verified) and Trivy (pinned v0.58.1). Docker builds use `services: docker`
with `size: 2x`. The hosted runner reaches the AKS API over the internet, so this works only while the API server is public.

**Later: self-hosted runner inside the VNet** (required once the cluster is private). Install the tools on the VM (the
installs are skipped when a tool is already present), add `runs-on: [self.hosted, linux.shell, mckesson.nonprod]` to the
steps (commented hint in `custom: deploy-dev`), and set `AZURE_AUTH_MODE=identity`. Use a separate runner and identity for
prod: anyone who can run a step on a runner gets that runner's access.

## Assumptions to verify in Bitbucket

- Merge keys (`<<: *anchor`) are accepted by Bitbucket's parser (the file parses as standard YAML).
- (Self-hosted later) The runner label `linux.shell` is correct for a Linux shell runner in your workspace.
- Deployment names: the pipeline uses the default categories (`test`, `staging`, `production`). Custom names such as
  `mckesson-onboarding-dev` may need to be created as environments within those categories.
- Step count and file size limits are well within the generated file.

## Adding a template

Add a `- step: &name` block under `definitions: steps:` with a comment header listing its variables and runner
needs, then reference it from `pipelines:`. Keep each step under about 30 lines where practical.

## Enabling the real deploy

The dry run comes first. Once `custom: deploy-dev` has passed on Bitbucket and its output has been reviewed, replace the
dry-run command at the end of the `build-and-dry-run` script with the commented real-deploy block directly below it.
That is a pipeline change and needs the two-confirmation process. Before the first real deploy, decide how Helm takes
over the existing `onboard` objects (see `infra/devops/README.md`); the server-side dry run will report conflicts if it
cannot. For prod, put `trigger: manual` on the single step so approval comes before the build.

## Not tested yet

The tool installs on the hosted runner (`apt` repo for Azure CLI, `az aks install-cli`, Trivy install script and
pinned version) have not been run on Bitbucket. Expect to adjust them after the first run.
