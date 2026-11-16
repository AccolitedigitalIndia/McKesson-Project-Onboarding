# Pipeline templates

`bitbucket-pipelines.yml` defines reusable step templates under `definitions: steps:` and assembles them under
`pipelines:`. Templates take no parameters. A template behaves differently per environment because the step that
uses it declares `deployment:` (which selects that Bitbucket Deployment's variables) and `runs-on:` (which selects
the runner). Reuse a template by merging it:

```yaml
- step:
    <<: *deploy-and-verify
    name: Deploy to mckesson-onboarding-dev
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
| `custom: deploy-dev`         | manual, any branch            | `build-push`, then `helm-dry-run` on the dev environment (**no deploy yet**)            |
| `custom: supabase-keepalive` | scheduled in the Bitbucket UI | unchanged from the previous pipeline                                                    |

## Templates

| Template                                        | Runs on            | Purpose                                                                                                                                                                                                                                                                                      |
| ----------------------------------------------- | ------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `validate-branch`                               | Bitbucket cloud    | Branch name must be `feature/*`, `bugfix/*`, `hotfix/*` (or `develop` for release PRs). Merge paths: feature/bugfix to `develop`, hotfix to `main`, `develop` to `main`. While no `develop` branch exists on the remote, feature/bugfix into `main` is allowed with a warning.               |
| `lint-typecheck`, `build`, `pre-commit`, `test` | Bitbucket cloud    | Unchanged from the previous pipeline.                                                                                                                                                                                                                                                        |
| `helm-lint`                                     | Bitbucket cloud    | Downloads Helm (pinned v3.17.3, checksum verified), lints and renders the chart with every `values-*.yaml`, then asserts the guard rails still reject unsafe input, skeleton files that still contain `REPLACE-ME`, and mock auth in prod.                                                   |
| `build-push`                                    | self-hosted runner | Signs in with the runner's managed identity, builds `bff-customer` and `web-customer` images tagged with the short commit SHA, fails on fixable HIGH/CRITICAL vulnerabilities (Trivy), pushes to ACR.                                                                                        |
| `helm-dry-run`                                  | self-hosted runner | Signs in, gets cluster credentials and runs `helm upgrade --install --dry-run=server --hide-secret`: the rendered objects are validated by the real API server and nothing is installed or upgraded. Needs Helm 3.13 or newer on the runner. **This is the only Helm call in use today.**    |
| `deploy-and-verify` (defined, **not used yet**) | self-hosted runner | Gets cluster credentials, runs `helm upgrade --install --atomic --wait`, then a smoke test through `kubectl port-forward` (API `/health`, web `/`). If the smoke test fails the release is rolled back with `helm rollback`. Works for a private cluster because it never uses a public URL. |

## Deployment variables

Set per environment under Repository settings > Deployments. Names are identical in every environment; only values differ.

| Variable                                  | Used by                                     | Example                                                  |
| ----------------------------------------- | ------------------------------------------- | -------------------------------------------------------- |
| `AZURE_CLIENT_ID`                         | build-push, helm-dry-run, deploy-and-verify | client ID of the runner's user-assigned managed identity |
| `AZURE_SUBSCRIPTION_ID`                   | both                                        | subscription of the target environment                   |
| `RESOURCE_GROUP`                          | helm-dry-run, deploy-and-verify             | `rg-mckesson-onboarding-account-dev`                     |
| `AKS_NAME`                                | helm-dry-run, deploy-and-verify             | `aks-mckesson-onboarding-dev`                            |
| `ACR_NAME` / `ACR_LOGIN_SERVER`           | build-push / both                           | registry name and `<name>.azurecr.io`                    |
| `NAMESPACE`                               | helm-dry-run, deploy-and-verify             | namespace to deploy into                                 |
| `VALUES_FILE`                             | helm-dry-run, deploy-and-verify             | `values-internal-dev.yaml`                               |
| `RELEASE_NAME`                            | helm-dry-run, deploy-and-verify             | optional, default `onboarding`                           |
| `VITE_API_BASE_URL`, `VITE_AUTH_PROVIDER` | build-push                                  | compiled into the web image                              |
| `VITE_OKTA_ISSUER`, `VITE_OKTA_CLIENT_ID` | build-push                                  | optional unless the provider is `okta`                   |

None of these is a secret. The pipeline holds no Azure credential: sign-in is `az login --identity` on the runner.

## Runner requirements (Linux shell runner, self-hosted, inside the VNet)

- Labels used by the pipeline: `self.hosted`, `linux.shell`, and `mckesson.nonprod` (dev and QA) or `mckesson.prod`.
- Tools on the VM: `az`, `docker`, `kubectl`, `kubelogin`, `helm`, `trivy`, `curl`.
- A user-assigned managed identity attached to the VM, with: AcrPush on the registry; AKS cluster user role and an
  RBAC writer role scoped to the target namespace.
- Use a separate runner and identity for prod. Anyone who can run a step on a runner gets that runner's access.

## Assumptions to verify in Bitbucket

- Merge keys (`<<: *anchor`) are accepted by Bitbucket's parser (the file parses as standard YAML).
- The runner label `linux.shell` is correct for a Linux shell runner in your workspace.
- Deployment names: the pipeline uses the default categories (`test`, `staging`, `production`). Custom names such as
  `mckesson-onboarding-dev` may need to be created as environments within those categories.
- Step count and file size limits are well within the generated file.

## Adding a template

Add a `- step: &name` block under `definitions: steps:` with a comment header listing its variables and runner
needs, then reference it from `pipelines:`. Keep each step under about 30 lines where practical.

## Enabling the real deploy

The dry run comes first. Once `custom: deploy-dev` has passed on the runner and its output has been reviewed, replace the
`helm-dry-run` step in `deploy-dev` with the `deploy-and-verify` step (a commented example is in the file). That is a
pipeline change and needs the two-confirmation process. Before the first real deploy, decide how Helm takes over the
existing `onboard` objects (see `infra/devops/README.md`); the server-side dry run will report conflicts if it cannot.
